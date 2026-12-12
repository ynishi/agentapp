//! JSONL ledger with a file lock: one record per line, one write, `sync_data`.

use std::fs::{File, OpenOptions};
use std::io::{ErrorKind, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use crate::adapter::ledger_line::{encode_line, from_line};
use crate::app::ports::{LedgerError, LedgerHandle, LedgerStore};
use crate::domain::outcome::Outcome;
use crate::domain::record::Record;

/// The ledger store over one file; the lock is on that file.
///
/// Only `create` makes the file. A run that finds it gone is told to run
/// `init` rather than silently starting a new chain, which would hide that the
/// history was lost.
pub struct FileLedger {
    path: PathBuf,
}

impl FileLedger {
    pub fn new(path: impl Into<PathBuf>) -> FileLedger {
        FileLedger { path: path.into() }
    }

    /// The ledger of `package` under the project `root`: `ledger.jsonl` in
    /// the directory named `package`, inside the state directory `.agentapp`
    /// of `root`.
    pub fn under(root: &Path, package: &str) -> FileLedger {
        FileLedger::new(root.join(".agentapp").join(package).join("ledger.jsonl"))
    }

    pub fn path(&self) -> &Path {
        &self.path
    }
}

fn io_error(error: std::io::Error) -> LedgerError {
    LedgerError::Io(format!("{:?}: {error}", error.kind()))
}

/// Parse the file's bytes; a bad line is `Broken` with its number.
///
/// Every record is written with its newline in one write, so a last line
/// without one was cut short, even when what is left happens to parse.
pub fn parse_ledger(data: &[u8]) -> Result<Vec<Record>, LedgerError> {
    if data.is_empty() {
        return Ok(Vec::new());
    }
    let lines: Vec<&[u8]> = data.split(|byte| *byte == b'\n').collect();
    if !lines[lines.len() - 1].is_empty() {
        return Err(LedgerError::Broken {
            line: lines.len(),
            reason: "last line is not terminated (cut short)".to_string(),
        });
    }
    lines[..lines.len() - 1]
        .iter()
        .enumerate()
        .map(|(index, raw)| parse_line(index + 1, raw))
        .collect()
}

fn parse_line(number: usize, raw: &[u8]) -> Result<Record, LedgerError> {
    let broken = |reason: String| LedgerError::Broken {
        line: number,
        reason,
    };
    let text = std::str::from_utf8(raw).map_err(|error| broken(error.to_string()))?;
    from_line(text).map_err(|error| broken(format!("{error:#}")))
}

struct FileHandle<'a> {
    file: &'a File,
}

impl FileHandle<'_> {
    fn read_all(&self) -> Result<Vec<u8>, LedgerError> {
        let mut file = self.file;
        file.seek(SeekFrom::Start(0)).map_err(io_error)?;
        let mut data = Vec::new();
        file.read_to_end(&mut data).map_err(io_error)?;
        Ok(data)
    }
}

impl LedgerHandle for FileHandle<'_> {
    fn records(&mut self) -> Result<Vec<Record>, LedgerError> {
        parse_ledger(&self.read_all()?)
    }

    fn append(&mut self, record: &Record) -> Result<(), LedgerError> {
        let mut file = self.file;
        let size = file.metadata().map_err(io_error)?.len();
        if size > 0 {
            file.seek(SeekFrom::End(-1)).map_err(io_error)?;
            let mut last = [0u8; 1];
            file.read_exact(&mut last).map_err(io_error)?;
            if last[0] != b'\n' {
                let lines = self
                    .read_all()?
                    .iter()
                    .filter(|byte| **byte == b'\n')
                    .count();
                return Err(LedgerError::Broken {
                    line: lines + 1,
                    reason: "last line is not terminated".to_string(),
                });
            }
        }
        let payload = format!("{}\n", encode_line(record));
        // The file is open for append, so this is one write at the end.
        let written = file.write(payload.as_bytes()).map_err(io_error)?;
        if written != payload.len() {
            return Err(LedgerError::Io(format!(
                "short write to ledger: {written} of {}",
                payload.len()
            )));
        }
        file.sync_data().map_err(io_error)
    }
}

impl LedgerStore for FileLedger {
    fn exists(&self) -> bool {
        self.path.is_file()
    }

    fn create(&self) -> Result<(), LedgerError> {
        if let Some(parent) = self.path.parent() {
            std::fs::create_dir_all(parent).map_err(io_error)?;
        }
        OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.path)
            .map(|_| ())
            .map_err(io_error)
    }

    fn transact(
        &self,
        work: &mut dyn FnMut(&mut dyn LedgerHandle) -> Result<Outcome, LedgerError>,
    ) -> Result<Outcome, LedgerError> {
        let file = match OpenOptions::new().read(true).append(true).open(&self.path) {
            Ok(file) => file,
            Err(error) if error.kind() == ErrorKind::NotFound => {
                return Err(LedgerError::Missing);
            }
            Err(error) => return Err(io_error(error)),
        };
        file.lock().map_err(io_error)?;
        let mut handle = FileHandle { file: &file };
        // Closing the file at the end of this call releases the lock.
        work(&mut handle)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::outcome::{ErrorInfo, RunResult};

    const GOLDEN: &str = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../conformance/golden/ledger.jsonl"
    );
    const SCRATCH: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/target/tmp/ledger_file_unit");

    fn golden_lines() -> Vec<String> {
        let text = std::fs::read_to_string(GOLDEN).unwrap();
        text.lines().map(str::to_string).collect()
    }

    fn placeholder() -> Outcome {
        Outcome::new(
            "x",
            "ai:bot",
            RunResult::Unusable(ErrorInfo::new("", "", "")),
            Vec::new(),
            None,
        )
    }

    fn scratch_ledger(name: &str, content: &str) -> FileLedger {
        let dir = PathBuf::from(SCRATCH);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join(name);
        std::fs::write(&path, content).unwrap();
        FileLedger::new(path)
    }

    fn read_in_transaction(ledger: &FileLedger) -> Result<Vec<Record>, LedgerError> {
        let mut read = None;
        ledger
            .transact(&mut |handle| {
                read = Some(handle.records());
                Ok(placeholder())
            })
            .unwrap();
        read.unwrap()
    }

    #[test]
    fn a_complete_ledger_is_read_in_order() {
        let lines = golden_lines();
        let ledger = scratch_ledger("complete.jsonl", &format!("{}\n", lines.join("\n")));
        let records = read_in_transaction(&ledger).unwrap();
        assert_eq!(records.len(), lines.len());
        assert_eq!(records[0].seq(), 1);
    }

    #[test]
    fn a_last_line_without_its_newline_is_broken_even_when_it_parses() {
        let lines = golden_lines();
        let content = format!("{}\n{}", lines[0], lines[1]);
        let ledger = scratch_ledger("cut_short.jsonl", &content);
        match read_in_transaction(&ledger) {
            Err(LedgerError::Broken { line, .. }) => assert_eq!(line, 2),
            other => panic!("expected a broken ledger, got {other:?}"),
        }
    }

    #[test]
    fn a_line_that_is_not_a_record_is_broken_with_its_number() {
        let lines = golden_lines();
        let content = format!("{}\nnot json\n", lines[0]);
        let ledger = scratch_ledger("bad_line.jsonl", &content);
        match read_in_transaction(&ledger) {
            Err(LedgerError::Broken { line, .. }) => assert_eq!(line, 2),
            other => panic!("expected a broken ledger, got {other:?}"),
        }
    }

    #[test]
    fn append_refuses_a_cut_short_tail() {
        let lines = golden_lines();
        let ledger = scratch_ledger("append_cut.jsonl", &lines[0]);
        let record = from_line(&lines[1]).unwrap();
        let mut appended = None;
        ledger
            .transact(&mut |handle| {
                appended = Some(handle.append(&record));
                Ok(placeholder())
            })
            .unwrap();
        assert!(matches!(
            appended.unwrap(),
            Err(LedgerError::Broken { line: 1, .. })
        ));
    }

    #[test]
    fn a_missing_file_is_missing_and_create_makes_it() {
        let path = PathBuf::from(SCRATCH).join("made").join("ledger.jsonl");
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
        let ledger = FileLedger::new(&path);
        assert!(!ledger.exists());
        assert_eq!(
            ledger.transact(&mut |_| Ok(placeholder())).unwrap_err(),
            LedgerError::Missing
        );
        ledger.create().unwrap();
        assert!(ledger.exists());
        assert!(read_in_transaction(&ledger).unwrap().is_empty());
    }
}
