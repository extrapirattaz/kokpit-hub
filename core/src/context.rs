//! What a model is given of a long conversation, as `kokpit_context.py`: all of it when it fits, otherwise notes on the
//! older part and the recent messages word for word. Sizes are characters, as Python counts them.

use std::sync::Arc;

use jiff::tz::TimeZone;
use jiff::Timestamp;

use crate::store::{Message, Notes};

const STEP: usize = 10;
const CHUNK_CHARS: usize = 90_000;
pub const LOOKUPS: usize = 4;

type Thread = [Arc<Message>];

pub fn size(messages: &Thread) -> usize {
    messages.iter().map(|m| m.size).sum()
}

/// The first `n` characters.
pub fn head(text: &str, n: usize) -> &str {
    text.char_indices().nth(n).map_or(text, |(i, _)| &text[..i])
}

/// Where the messages given word for word start: at `noted`, or before it as far as `chars` allow. It moves by steps, so
/// that the model's server can reuse what it has already read.
fn more(messages: &Thread, noted: usize, chars: usize) -> usize {
    let (mut start, mut total) = (noted, size(&messages[noted..]));
    while start > 0 && total + messages[start - 1].size <= chars {
        start -= 1;
        total += messages[start].size;
    }
    start = (start.div_ceil(STEP) * STEP).min(noted);
    while start < noted && messages[start].role != "user" {
        start += 1;
    }
    start
}

/// What goes to the model: `older` is still to be read for the notes, `kept` is given word for word.
#[derive(Debug, PartialEq)]
pub struct Split<'a> {
    pub notes: String,
    pub older: &'a Thread,
    pub kept: &'a Thread,
}

pub fn split<'a>(messages: &'a Thread, notes: Option<&Notes>, chars: usize) -> Split<'a> {
    if size(messages) <= chars {
        return Split { notes: String::new(), older: &[], kept: messages };
    }
    let (text, upto) = notes.map_or(("", 0), |n| (n.text.as_str(), n.upto));
    let noted = messages.iter().position(|m| m.id > upto).unwrap_or(messages.len());
    let (rest, long) = (&messages[noted..], text.chars().count());
    let room = chars - chars / LOOKUPS;
    if !text.is_empty() && long + size(rest) <= room {
        let start = more(messages, noted, (chars / 2).min(room - long));
        return Split { notes: text.into(), older: &[], kept: &messages[start..] };
    }
    let (mut from, mut total) = (rest.len(), 0);
    while from > 0 {
        total += rest[from - 1].size;
        if total > chars / 2 && from < rest.len() {
            break;
        }
        from -= 1;
    }
    while rest.len() > from + 1 && rest[from].role != "user" {
        from += 1; // an answer without its question goes with the older part
    }
    Split { notes: text.into(), older: &rest[..from], kept: &rest[from..] }
}

fn day(when: i64) -> String {
    Timestamp::from_second(when).unwrap_or_default().to_zoned(TimeZone::system()).strftime("%Y-%m-%d %H:%M").to_string()
}

pub fn written(messages: &Thread) -> String {
    let one = |m: &Arc<Message>| {
        let who = if m.role == "user" { "person" } else { "assistant" };
        format!("[{} · {} · {who}]\n{}", m.n, day(m.created), m.content)
    };
    messages.iter().map(one).collect::<Vec<_>>().join("\n\n")
}

/// How much of the older part is read at once for the notes: larger pieces lose details.
pub fn piece_chars(chars: usize) -> usize {
    CHUNK_CHARS.min(chars / 2)
}

pub fn pieces(messages: &Thread, chars: usize) -> Vec<&Thread> {
    let (mut out, mut from) = (Vec::new(), 0);
    for i in 0..messages.len() {
        if i > from && size(&messages[from..=i]) > chars {
            out.push(&messages[from..i]);
            from = i;
        }
    }
    if from < messages.len() {
        out.push(&messages[from..]);
    }
    out
}

/// A text cut in parts of `size` characters.
pub fn parts(text: &str, size: usize) -> Vec<String> {
    text.chars().collect::<Vec<_>>().chunks(size.max(1)).map(|c| c.iter().collect()).collect()
}

/// What the model is told about the part it does not see word for word.
pub fn note(text: &str, messages: &Thread, kept: usize) -> String {
    if kept == messages.len() {
        return String::new();
    }
    let head = format!(
        "This conversation has {} messages since {}. You see the last {kept} word for word. The first {} are kept in full: use \
         search_conversation and read_conversation whenever the person refers to them or a detail is missing. Never say you forgot.",
        messages.len(), day(messages[0].created), messages.len() - kept);
    if text.is_empty() { head } else { format!("{head}\n\nNotes on the earlier part:\n{text}") }
}

/// The messages as a model takes them: from the person first, then in turns (an answer stopped before its first word leaves
/// two questions in a row, which some models refuse).
pub fn given(messages: &Thread) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    for m in messages {
        match out.last_mut() {
            Some((role, content)) if *role == m.role => {
                content.push_str("\n\n");
                content.push_str(&m.content);
            }
            None if m.role != "user" => {}
            _ => out.push((m.role.clone(), m.content.clone())),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn thread(n: usize, size: usize) -> Vec<Arc<Message>> {
        (0..n).map(|i| {
            let content = format!("{i} {}", "é".repeat(size));
            Arc::new(Message { n: i + 1, id: i as i64 + 1, role: if i % 2 == 0 { "user" } else { "assistant" }.into(),
                               size: content.chars().count(), content, created: 0 })
        }).collect()
    }

    #[test]
    fn the_room_left_by_the_notes_is_filled_word_for_word() {
        let t = thread(101, 1000);
        for upto in [100, 80, 70] {
            let notes = Notes { upto, text: "N".repeat(5000) };
            let s = split(&t, Some(&notes), 60_000);
            assert!(s.older.is_empty() && s.kept.len() >= 20 && s.kept[0].role == "user" && s.kept.last() == t.last());
            assert!(5000 + size(s.kept) <= 60_000 && s.kept[0].id <= upto + 1);
        }
        let s = split(&t, None, 60_000);
        assert_eq!(s.older.len() + s.kept.len(), t.len());
        assert!(size(s.kept) <= 30_000 && s.kept[0].role == "user");
        assert_eq!(split(&t, None, 200_000).kept.len(), 101);
    }

    #[test]
    fn every_older_message_is_in_one_piece() {
        let t = thread(9, 100);
        let p = pieces(&t, 250);
        assert_eq!(p.iter().map(|x| x.len()).collect::<Vec<_>>(), [2, 2, 2, 2, 1]);
        assert_eq!(pieces(&t, 10).len(), 9); // one longer than a piece goes alone
        assert!(pieces(&[], 10).is_empty());
        assert_eq!(parts("éàü", 2), ["éà", "ü"]);
        assert_eq!((head("éàü", 2), head("é", 5)), ("éà", "é"));
    }

    #[test]
    fn a_model_gets_turns_from_the_person_first() {
        let mut t = thread(4, 1);
        t.remove(0);
        t.insert(1, t[1].clone());
        assert_eq!(given(&t).iter().map(|(r, _)| r.as_str()).collect::<Vec<_>>(), ["user", "assistant"]);
        assert_eq!(given(&t)[0].1, "2 é\n\n2 é");
    }
}
