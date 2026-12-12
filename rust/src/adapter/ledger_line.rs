//! Ledger line: a record's stored form (the same keys and bytes as the Python implementation), its hash, and reading a line back.
//!
//! The hash of a record is defined over its stored form, so the bytes of an
//! existing ledger must not change; `conformance/golden/ledger.jsonl` pins them.
//! serde reads a line. A line is written by `canonical_json` below, by hand,
//! because serde_json writes a float differently from Python's `repr`.

use std::collections::BTreeMap;

use anyhow::{Context, Result, bail};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::app::chain::RecordCodec;
use crate::domain::record::{
    Effect, Entry, Fields, Invocation, Record, Scalar, Status, TransitionRef,
};

const KIND_CALL: &str = "call";
const KIND_APP_CHANGED: &str = "app-changed";
/// The command an app-changed record is stored under: the same word as its kind.
const APP_CHANGED_COMMAND: &str = KIND_APP_CHANGED;

#[derive(Clone, Debug, PartialEq, Deserialize)]
pub struct StoredInvocation {
    pub actor: String,
    pub command: String,
    pub args: Vec<String>,
    pub time: String,
    pub app_version: String,
    /// Null is written on a call, not left out; a line without the key reads as null.
    #[serde(default)]
    pub previous_version: Option<String>,
}

/// A value of a transition's `fields`. An integer stays an int and anything
/// with a `.` or an exponent is a float.
#[derive(Clone, Debug, PartialEq, Deserialize)]
#[serde(untagged)]
pub enum StoredScalar {
    Bool(bool),
    Int(i64),
    /// An integer above the range of `Int`. It is read only to be refused: kept
    /// as a float, it would be written back with other digits and break the hash.
    /// An integer beyond u64 still reads as a float (a known limit).
    TooBig(u64),
    Float(f64),
    Str(String),
}

#[derive(Clone, Debug, PartialEq, Deserialize)]
pub struct StoredTransition {
    pub subject: String,
    pub transition: String,
    #[serde(rename = "from", default)]
    pub from_state: Option<String>,
    #[serde(rename = "to")]
    pub to_state: String,
    /// Left out when the transition decided none.
    #[serde(default)]
    pub fields: Option<BTreeMap<String, StoredScalar>>,
}

/// Everything a record stores except its hash: what the hash is computed over.
#[derive(Clone, Debug, PartialEq)]
pub struct StoredBody {
    pub seq: u64,
    pub prev: String,
    pub kind: String,
    pub invocation: StoredInvocation,
    pub status: String,
    pub transition: Option<StoredTransition>,
}

/// The whole stored record: a line as it is read.
#[derive(Clone, Debug, PartialEq, Deserialize)]
pub struct StoredRecord {
    pub seq: u64,
    pub prev: String,
    pub kind: String,
    pub invocation: StoredInvocation,
    pub status: String,
    #[serde(default)]
    pub transition: Option<StoredTransition>,
    pub hash: String,
}

/// The one mapper from an entry to its stored form (without the hash).
///
/// The values an entry does not hold are written as constants here: a call
/// has a null `previous_version`; an app-changed record is stored as the
/// command `app-changed` with no arguments, ok, and no transition.
pub fn stored_body(seq: u64, prev: &str, entry: &Entry) -> StoredBody {
    match entry {
        Entry::Call { invocation, effect } => {
            let (status, transition) = match effect {
                Effect::Applied(reference) => (Status::Ok, Some(stored_transition(reference))),
                Effect::Unapplied(status) => (*status, None),
            };
            StoredBody {
                seq,
                prev: prev.to_string(),
                kind: KIND_CALL.to_string(),
                invocation: StoredInvocation {
                    actor: invocation.actor().to_string(),
                    command: invocation.command().to_string(),
                    args: invocation.args().to_vec(),
                    time: invocation.time().to_string(),
                    app_version: invocation.app_version().to_string(),
                    previous_version: None,
                },
                status: status.as_str().to_string(),
                transition,
            }
        }
        Entry::AppChanged {
            actor,
            time,
            app_version,
            previous_version,
        } => StoredBody {
            seq,
            prev: prev.to_string(),
            kind: KIND_APP_CHANGED.to_string(),
            invocation: StoredInvocation {
                actor: actor.clone(),
                command: APP_CHANGED_COMMAND.to_string(),
                args: Vec::new(),
                time: time.clone(),
                app_version: app_version.clone(),
                previous_version: Some(previous_version.clone()),
            },
            status: Status::Ok.as_str().to_string(),
            transition: None,
        },
    }
}

/// The stored form of `record`, without its hash.
pub fn to_stored(record: &Record) -> StoredBody {
    stored_body(record.seq(), record.prev(), record.entry())
}

fn stored_transition(reference: &TransitionRef) -> StoredTransition {
    // `fields` is left out when there are none, so a record made without
    // fields hashes as it always did.
    let fields = if reference.fields().is_empty() {
        None
    } else {
        Some(
            reference
                .fields()
                .pairs()
                .iter()
                .map(|(name, value)| (name.clone(), stored_scalar(value)))
                .collect(),
        )
    };
    StoredTransition {
        subject: reference.subject().to_string(),
        transition: reference.transition().to_string(),
        from_state: reference.from_state().map(str::to_string),
        to_state: reference.to_state().to_string(),
        fields,
    }
}

fn stored_scalar(value: &Scalar) -> StoredScalar {
    match value {
        Scalar::Str(text) => StoredScalar::Str(text.clone()),
        Scalar::Int(number) => StoredScalar::Int(*number),
        Scalar::Float(number) => StoredScalar::Float(*number),
        Scalar::Bool(flag) => StoredScalar::Bool(*flag),
    }
}

/// The entry of a stored line; the one place a line's kind and values are judged.
///
/// A call with a `previous_version`, a call that names a transition and is not
/// ok, an app-changed record with another command, arguments, status or a
/// transition than `stored_body` writes for one, or one without a previous
/// version, is not a record.
fn entry_from(raw: &StoredRecord) -> Result<Entry> {
    let status =
        Status::parse(&raw.status).with_context(|| format!("{:?} is not a status", raw.status))?;
    let stored = &raw.invocation;
    match raw.kind.as_str() {
        KIND_CALL => {
            if stored.previous_version.is_some() {
                bail!("a call record has a previous_version");
            }
            let invocation = Invocation::new(
                stored.actor.clone(),
                stored.command.clone(),
                stored.args.clone(),
                stored.time.clone(),
                stored.app_version.clone(),
            );
            let Some(transition) = &raw.transition else {
                return Ok(Entry::Call {
                    invocation,
                    effect: Effect::Unapplied(status),
                });
            };
            if status != Status::Ok {
                bail!(
                    "a call record that is {} names a transition",
                    status.as_str()
                );
            }
            Ok(Entry::Call {
                invocation,
                effect: Effect::Applied(reference_from(transition)?),
            })
        }
        KIND_APP_CHANGED => {
            let as_written = stored.command == APP_CHANGED_COMMAND
                && stored.args.is_empty()
                && status == Status::Ok
                && raw.transition.is_none();
            if !as_written {
                bail!(
                    "an app-changed record has another command, arguments, status or \
                     transition than one is written with"
                );
            }
            let Some(previous_version) = &stored.previous_version else {
                bail!("an app-changed record has no previous_version");
            };
            Ok(Entry::AppChanged {
                actor: stored.actor.clone(),
                time: stored.time.clone(),
                app_version: stored.app_version.clone(),
                previous_version: previous_version.clone(),
            })
        }
        other => bail!("{other:?} is not a record kind"),
    }
}

fn reference_from(stored: &StoredTransition) -> Result<TransitionRef> {
    let pairs = stored
        .fields
        .iter()
        .flatten()
        .map(|(name, value)| {
            let scalar = match value {
                StoredScalar::Str(text) => Scalar::Str(text.clone()),
                StoredScalar::Int(number) => Scalar::Int(*number),
                StoredScalar::TooBig(number) => {
                    bail!("{name}: the integer {number} is outside the range a record keeps")
                }
                StoredScalar::Float(number) => Scalar::Float(*number),
                StoredScalar::Bool(flag) => Scalar::Bool(*flag),
            };
            Ok((name.clone(), scalar))
        })
        .collect::<Result<Vec<_>>>()?;
    Ok(TransitionRef::new(
        stored.subject.clone(),
        stored.transition.clone(),
        stored.from_state.as_deref(),
        stored.to_state.clone(),
        Fields::of(pairs)?,
    ))
}

/// The record a stored line holds. An error for a line that is not JSON of the
/// stored shape or whose values no record has.
pub fn from_line(line: &str) -> Result<Record> {
    let raw: StoredRecord =
        serde_json::from_str(line).context("a ledger line is not a stored record")?;
    let entry = entry_from(&raw)?;
    Ok(Record::restore(raw.seq, raw.prev, entry, raw.hash))
}

/// A JSON value, as far as the stored form needs one.
enum Json {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    Array(Vec<Json>),
    Object(BTreeMap<String, Json>),
}

impl Json {
    fn text(value: &str) -> Json {
        Json::Str(value.to_string())
    }

    fn optional_text(value: &Option<String>) -> Json {
        value.as_deref().map_or(Json::Null, Json::text)
    }

    fn object(pairs: Vec<(&str, Json)>) -> Json {
        Json::Object(
            pairs
                .into_iter()
                .map(|(key, value)| (key.to_string(), value))
                .collect(),
        )
    }

    /// Written as `json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
    fn write(&self, out: &mut String) {
        match self {
            Json::Null => out.push_str("null"),
            Json::Bool(true) => out.push_str("true"),
            Json::Bool(false) => out.push_str("false"),
            Json::Int(number) => out.push_str(&number.to_string()),
            Json::Float(number) => out.push_str(&float_repr(*number)),
            Json::Str(text) => write_string(text, out),
            Json::Array(items) => {
                out.push('[');
                for (index, item) in items.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    item.write(out);
                }
                out.push(']');
            }
            Json::Object(members) => {
                // A BTreeMap of String is ordered by code point, as sort_keys is.
                out.push('{');
                for (index, (key, value)) in members.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    write_string(key, out);
                    out.push(':');
                    value.write(out);
                }
                out.push('}');
            }
        }
    }
}

fn write_string(text: &str, out: &mut String) {
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

/// A finite float written as Python's `repr` writes it: the shortest digits
/// that read back to the same value, positional for a decimal exponent from
/// -4 up to 15 and scientific (`1e+20`, `1.5e-05`) otherwise.
fn float_repr(number: f64) -> String {
    let sign = if number.is_sign_negative() { "-" } else { "" };
    // `{:e}` gives the shortest round-trip digits: `1.5e-5`, `1e20`, `0e0`.
    let shortest = format!("{:e}", number.abs());
    let (mantissa, exponent) = shortest
        .split_once('e')
        .expect("`{:e}` of a float has an exponent");
    let exponent: i32 = exponent
        .parse()
        .expect("the exponent of `{:e}` is a number");
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    if (-4..16).contains(&exponent) {
        if exponent >= 0 {
            let whole_len = exponent as usize + 1;
            if digits.len() <= whole_len {
                let zeros = "0".repeat(whole_len - digits.len());
                format!("{sign}{digits}{zeros}.0")
            } else {
                format!("{sign}{}.{}", &digits[..whole_len], &digits[whole_len..])
            }
        } else {
            let zeros = "0".repeat((-exponent - 1) as usize);
            format!("{sign}0.{zeros}{digits}")
        }
    } else {
        let mut scientific = format!("{sign}{}", &digits[..1]);
        if digits.len() > 1 {
            scientific.push('.');
            scientific.push_str(&digits[1..]);
        }
        let exponent_sign = if exponent < 0 { '-' } else { '+' };
        format!("{scientific}e{exponent_sign}{:02}", exponent.abs())
    }
}

fn scalar_json(value: &StoredScalar) -> Json {
    match value {
        StoredScalar::Str(text) => Json::text(text),
        StoredScalar::Int(number) => Json::Int(*number),
        StoredScalar::TooBig(_) => unreachable!("a record never holds an integer outside i64"),
        StoredScalar::Float(number) => Json::Float(*number),
        StoredScalar::Bool(flag) => Json::Bool(*flag),
    }
}

fn transition_json(transition: &Option<StoredTransition>) -> Json {
    let Some(transition) = transition else {
        return Json::Null;
    };
    let mut pairs = vec![
        ("subject", Json::text(&transition.subject)),
        ("transition", Json::text(&transition.transition)),
        ("from", Json::optional_text(&transition.from_state)),
        ("to", Json::text(&transition.to_state)),
    ];
    if let Some(fields) = &transition.fields {
        let members = fields
            .iter()
            .map(|(name, value)| (name.as_str(), scalar_json(value)))
            .collect();
        pairs.push(("fields", Json::object(members)));
    }
    Json::object(pairs)
}

fn body_pairs(body: &StoredBody) -> Vec<(&'static str, Json)> {
    let invocation = &body.invocation;
    vec![
        ("seq", Json::Int(body.seq as i64)),
        ("prev", Json::text(&body.prev)),
        ("kind", Json::text(&body.kind)),
        (
            "invocation",
            Json::object(vec![
                ("actor", Json::text(&invocation.actor)),
                ("command", Json::text(&invocation.command)),
                (
                    "args",
                    Json::Array(invocation.args.iter().map(|arg| Json::text(arg)).collect()),
                ),
                ("time", Json::text(&invocation.time)),
                ("app_version", Json::text(&invocation.app_version)),
                (
                    "previous_version",
                    Json::optional_text(&invocation.previous_version),
                ),
            ]),
        ),
        ("status", Json::text(&body.status)),
        ("transition", transition_json(&body.transition)),
    ]
}

/// The bytes a record is hashed over: the stored body as compact JSON with its
/// keys sorted and non-ASCII text written as it is. Equal to Python's
/// `json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
pub fn canonical_json(body: &StoredBody) -> String {
    let mut out = String::new();
    Json::object(body_pairs(body)).write(&mut out);
    out
}

/// The hash over `canonical_json`, with SHA-256, as lowercase hex.
#[derive(Clone, Copy, Debug, Default)]
pub struct Sha256Codec;

impl RecordCodec for Sha256Codec {
    fn hash(&self, seq: u64, prev: &str, entry: &Entry) -> String {
        let body = stored_body(seq, prev, entry);
        let digest = Sha256::digest(canonical_json(&body).as_bytes());
        digest.iter().map(|byte| format!("{byte:02x}")).collect()
    }
}

/// A record as its ledger line: the body and the hash, canonical, without a newline.
pub fn encode_line(record: &Record) -> String {
    let mut pairs = body_pairs(&to_stored(record));
    pairs.push(("hash", Json::text(record.hash())));
    let mut out = String::new();
    Json::object(pairs).write(&mut out);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn floats_are_written_as_python_repr() {
        let cases = [
            (0.1, "0.1"),
            (1.0, "1.0"),
            (1e20, "1e+20"),
            (1e16, "1e+16"),
            (1e15, "1000000000000000.0"),
            (0.0001, "0.0001"),
            (0.00001, "1e-05"),
            (123.456, "123.456"),
            (-2.5, "-2.5"),
            (0.0, "0.0"),
            (1.5e-5, "1.5e-05"),
            (1e100, "1e+100"),
            (1.5e300, "1.5e+300"),
            (123456789012345680.0, "1.2345678901234568e+17"),
        ];
        for (number, text) in cases {
            assert_eq!(float_repr(number), text, "for {number:e}");
        }
    }

    #[test]
    fn strings_are_escaped_as_python_does_without_ensure_ascii() {
        let mut out = String::new();
        write_string("a\"b\\c\n\r\t\u{08}\u{0c}\u{01}\u{7f}é☕", &mut out);
        assert_eq!(out, "\"a\\\"b\\\\c\\n\\r\\t\\b\\f\\u0001\u{7f}é☕\"");
    }

    #[test]
    fn a_line_with_an_impossible_combination_is_refused() {
        let refused_with_transition = r#"{"hash":"h","invocation":{"actor":"ai:bot","app_version":"v1","args":[],"command":"x","previous_version":null,"time":"t"},"kind":"call","prev":"p","seq":1,"status":"refused","transition":{"from":null,"subject":"P-1","to":"draft","transition":"new"}}"#;
        assert!(from_line(refused_with_transition).is_err());
        let call_with_previous = r#"{"hash":"h","invocation":{"actor":"ai:bot","app_version":"v1","args":[],"command":"x","previous_version":"v0","time":"t"},"kind":"call","prev":"p","seq":1,"status":"ok","transition":null}"#;
        assert!(from_line(call_with_previous).is_err());
        let changed_without_previous = r#"{"hash":"h","invocation":{"actor":"ai:bot","app_version":"v1","args":[],"command":"app-changed","previous_version":null,"time":"t"},"kind":"app-changed","prev":"p","seq":1,"status":"ok","transition":null}"#;
        assert!(from_line(changed_without_previous).is_err());
        let changed_with_args = r#"{"hash":"h","invocation":{"actor":"ai:bot","app_version":"v1","args":["x"],"command":"app-changed","previous_version":"v0","time":"t"},"kind":"app-changed","prev":"p","seq":1,"status":"ok","transition":null}"#;
        assert!(from_line(changed_with_args).is_err());
    }

    fn line_with_field(value: &str) -> String {
        format!(
            r#"{{"hash":"h","invocation":{{"actor":"ai:bot","app_version":"v1","args":[],"command":"new","previous_version":null,"time":"t"}},"kind":"call","prev":"p","seq":1,"status":"ok","transition":{{"fields":{{"n":{value}}},"from":null,"subject":"P-1","to":"draft","transition":"new"}}}}"#
        )
    }

    #[test]
    fn a_float_with_long_digits_reads_back_to_the_same_bytes() {
        for value in [
            "0.30000000000000004",
            "1.2345678901234568e+17",
            "2.2250738585072014e-308",
        ] {
            let line = line_with_field(value);
            let record = from_line(&line).unwrap();
            assert_eq!(encode_line(&record), line, "{value}");
        }
    }

    #[test]
    fn an_integer_above_i64_is_refused() {
        assert!(from_line(&line_with_field("9223372036854775808")).is_err());
        assert!(from_line(&line_with_field("9223372036854775807")).is_ok());
    }
}
