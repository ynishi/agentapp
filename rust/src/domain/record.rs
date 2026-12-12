//! Record: one ledger entry, as a value. Its stored form and its hash belong to the adapter.

use anyhow::{Result, bail};

/// How a run ended.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    Ok,
    Refused,
    Failed,
    Unusable,
}

impl Status {
    pub const fn as_str(self) -> &'static str {
        match self {
            Status::Ok => "ok",
            Status::Refused => "refused",
            Status::Failed => "failed",
            Status::Unusable => "unusable",
        }
    }

    pub fn parse(text: &str) -> Option<Status> {
        match text {
            "ok" => Some(Status::Ok),
            "refused" => Some(Status::Refused),
            "failed" => Some(Status::Failed),
            "unusable" => Some(Status::Unusable),
            _ => None,
        }
    }
}

/// A value a record may keep. An int and a float stay apart.
#[derive(Clone, Debug, PartialEq)]
pub enum Scalar {
    Str(String),
    Int(i64),
    Float(f64),
    Bool(bool),
}

/// What a transition decided, as named scalar values (a viewpoint's title, say).
///
/// Held as pairs ordered by name, so the value always serializes the same way.
/// `Fields::of` is the only place that judges whether a value may be kept.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Fields {
    pairs: Vec<(String, Scalar)>,
}

impl Fields {
    /// The fields for `pairs`. A float must be finite (the record is hashed
    /// over its JSON, which has no NaN or infinity) and a name may be given once.
    pub fn of<I, K>(pairs: I) -> Result<Fields>
    where
        I: IntoIterator<Item = (K, Scalar)>,
        K: Into<String>,
    {
        let mut pairs: Vec<(String, Scalar)> = pairs
            .into_iter()
            .map(|(name, value)| (name.into(), value))
            .collect();
        for (name, value) in &pairs {
            if let Scalar::Float(number) = value {
                if !number.is_finite() {
                    bail!("{name}: {number} is not a finite number");
                }
            }
        }
        pairs.sort_by(|a, b| a.0.cmp(&b.0));
        if let Some(twice) = pairs.windows(2).find(|pair| pair[0].0 == pair[1].0) {
            bail!("{}: a field name is given twice", twice[0].0);
        }
        Ok(Fields { pairs })
    }

    pub fn is_empty(&self) -> bool {
        self.pairs.is_empty()
    }

    /// The pairs, ordered by name.
    pub fn pairs(&self) -> &[(String, Scalar)] {
        &self.pairs
    }

    pub fn get(&self, name: &str) -> Option<&Scalar> {
        self.pairs
            .iter()
            .find(|(key, _)| key == name)
            .map(|(_, value)| value)
    }

    /// These fields with `newer` laid over them: a name in both takes the newer
    /// value. Both were already checked, so the result needs no check.
    pub fn overlaid(&self, newer: &Fields) -> Fields {
        let mut pairs: Vec<(String, Scalar)> = self
            .pairs
            .iter()
            .filter(|(name, _)| newer.get(name).is_none())
            .cloned()
            .collect();
        pairs.extend(newer.pairs.iter().cloned());
        pairs.sort_by(|a, b| a.0.cmp(&b.0));
        Fields { pairs }
    }
}

/// What was run. `time` and `app_version` are values given by the caller.
#[derive(Clone, Debug, PartialEq)]
pub struct Invocation {
    actor: String,
    command: String,
    args: Vec<String>,
    time: String,
    app_version: String,
}

impl Invocation {
    pub fn new(
        actor: impl Into<String>,
        command: impl Into<String>,
        args: Vec<String>,
        time: impl Into<String>,
        app_version: impl Into<String>,
    ) -> Invocation {
        Invocation {
            actor: actor.into(),
            command: command.into(),
            args,
            time: time.into(),
            app_version: app_version.into(),
        }
    }

    pub fn actor(&self) -> &str {
        &self.actor
    }

    pub fn command(&self) -> &str {
        &self.command
    }

    pub fn args(&self) -> &[String] {
        &self.args
    }

    pub fn time(&self) -> &str {
        &self.time
    }

    pub fn app_version(&self) -> &str {
        &self.app_version
    }
}

/// The transition a record applied. `fields` are the values it decided, if any.
#[derive(Clone, Debug, PartialEq)]
pub struct TransitionRef {
    subject: String,
    transition: String,
    from_state: Option<String>,
    to_state: String,
    fields: Fields,
}

impl TransitionRef {
    pub fn new(
        subject: impl Into<String>,
        transition: impl Into<String>,
        from_state: Option<&str>,
        to_state: impl Into<String>,
        fields: Fields,
    ) -> TransitionRef {
        TransitionRef {
            subject: subject.into(),
            transition: transition.into(),
            from_state: from_state.map(str::to_string),
            to_state: to_state.into(),
            fields,
        }
    }

    pub fn subject(&self) -> &str {
        &self.subject
    }

    pub fn transition(&self) -> &str {
        &self.transition
    }

    pub fn from_state(&self) -> Option<&str> {
        self.from_state.as_deref()
    }

    pub fn to_state(&self) -> &str {
        &self.to_state
    }

    pub fn fields(&self) -> &Fields {
        &self.fields
    }
}

/// What a call did to the subjects. A call that applied a transition is ok, so
/// "refused, yet with a transition" cannot be built.
#[derive(Clone, Debug, PartialEq)]
pub enum Effect {
    Applied(TransitionRef),
    /// No transition; the status says how the run ended (ok for a command with none).
    Unapplied(Status),
}

#[derive(Clone, Debug, PartialEq)]
pub enum Entry {
    /// A run of a command, and what it did to the subjects.
    Call {
        invocation: Invocation,
        effect: Effect,
    },
    /// The app's version moved from `previous_version` to `app_version`.
    AppChanged {
        actor: String,
        time: String,
        app_version: String,
        previous_version: String,
    },
}

/// One ledger entry: its place in the chain (`seq`, `prev`, `hash`) and its entry.
///
/// The domain never computes a hash. A new record is sealed by the app's
/// `chain::append`, which gets the hash from a codec; a stored record is
/// restored by the adapter's mapper, which read the hash from the line.
#[derive(Clone, Debug, PartialEq)]
pub struct Record {
    seq: u64,
    prev: String,
    entry: Entry,
    hash: String,
}

impl Record {
    /// A new record, with the hash its codec computed. For `chain::append`
    /// only: crate-private, so no other layer can make up a seq, prev or hash.
    pub(crate) fn seal(seq: u64, prev: String, entry: Entry, hash: String) -> Record {
        Record {
            seq,
            prev,
            entry,
            hash,
        }
    }

    /// A stored record, as the adapter read it. Whether it holds is `chain::verify`'s question.
    /// For the adapter's mapper only (crate-private).
    pub(crate) fn restore(seq: u64, prev: String, entry: Entry, hash: String) -> Record {
        Record {
            seq,
            prev,
            entry,
            hash,
        }
    }

    pub fn seq(&self) -> u64 {
        self.seq
    }

    pub fn prev(&self) -> &str {
        &self.prev
    }

    pub fn entry(&self) -> &Entry {
        &self.entry
    }

    pub fn hash(&self) -> &str {
        &self.hash
    }

    /// The app version this record was written under.
    pub fn app_version(&self) -> &str {
        match &self.entry {
            Entry::Call { invocation, .. } => invocation.app_version(),
            Entry::AppChanged { app_version, .. } => app_version,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fields_of_refuses_nan_and_infinity() {
        assert!(Fields::of([("x", Scalar::Float(f64::NAN))]).is_err());
        assert!(Fields::of([("x", Scalar::Float(f64::INFINITY))]).is_err());
        assert!(Fields::of([("x", Scalar::Float(f64::NEG_INFINITY))]).is_err());
        assert!(Fields::of([("x", Scalar::Float(1.5))]).is_ok());
    }

    #[test]
    fn fields_are_ordered_by_name() {
        let fields = Fields::of([("b", Scalar::Int(2)), ("a", Scalar::Bool(true))]).unwrap();
        let names: Vec<&str> = fields
            .pairs()
            .iter()
            .map(|(name, _)| name.as_str())
            .collect();
        assert_eq!(names, ["a", "b"]);
        assert_eq!(fields.get("b"), Some(&Scalar::Int(2)));
    }
}
