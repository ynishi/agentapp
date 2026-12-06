//! What the people who write the commands of an app use.
//!
//! A command reads its arguments (`arg`), the subject it acts on (`subject_of`),
//! says what it did (`text`, `text_data`), stops on purpose (`failed`), and, if
//! it reads the ledger, reads the subjects of it (`subjects`) and does not fold
//! the records itself.

use clap::ArgMatches;

use crate::app::run::Exec;
use crate::domain::fold::{Subject, project};
use crate::domain::machine::AtSubject;
use crate::domain::outcome::{Data, DataValue, ErrorInfo, FailedRun};
use crate::domain::record::{Record, Scalar};

/// The text the argument `id` was given, or an empty text if it was not.
pub fn arg(matches: &ArgMatches, id: &str) -> String {
    matches.get_one::<String>(id).cloned().unwrap_or_default()
}

/// The id of the subject the run acts on.
pub fn subject_of(at: Option<&AtSubject>) -> String {
    at.map_or(String::new(), |at| at.subject().to_string())
}

/// A text as a value of a command's data.
pub fn text(value: impl Into<String>) -> DataValue {
    DataValue::Scalar(Scalar::Str(value.into()))
}

/// The data of a command that is a few named texts.
pub fn text_data<const N: usize>(pairs: [(&str, String); N]) -> Data {
    Data::of(pairs.into_iter().map(|(name, value)| (name, text(value))))
}

/// A command that stopped on purpose: it asks for exit code 1, and says what is
/// wrong in the words every implementation uses for it.
pub fn failed(command: &str, what: impl Into<String>) -> Exec {
    let error = ErrorInfo::new(
        what,
        format!("'{command}' raised CommandError"),
        "read what and correct the input or the state it names",
    );
    Exec::Failed(FailedRun::new(error, 1, Data::default(), ""))
}

/// Every subject of the ledger, in order of first appearance: what a command
/// that reads folds the records into.
pub fn subjects(records: &[Record]) -> Vec<Subject> {
    project(records)
}

#[cfg(test)]
mod tests {
    use clap::Arg;

    use super::*;

    #[test]
    fn an_argument_not_given_is_an_empty_text() {
        let matches = clap::Command::new("x")
            .arg(Arg::new("given"))
            .arg(Arg::new("absent"))
            .get_matches_from(["x", "one"]);
        assert_eq!(arg(&matches, "given"), "one");
        assert_eq!(arg(&matches, "absent"), "");
    }

    #[test]
    fn no_subject_is_an_empty_id_and_no_records_make_no_subjects() {
        assert_eq!(subject_of(None), "");
        assert!(subjects(&[]).is_empty());
    }

    #[test]
    fn a_failed_command_asks_for_exit_code_1() {
        assert!(matches!(failed("show", "no such thing"), Exec::Failed(_)));
    }
}
