//! outline: the declarations of C and C++ files with their line spans and sizes.

use crate::util::*;
use serde_json::{Value, json};
use std::path::Path;

pub const HELP: &str = "\
cpp2rust-tools outline - the declarations of C and C++ files, with line spans and sizes.

Lists namespaces' contents, classes, structs, unions and enums with their members,
functions and brace-initialized data, each with its first and last line, its physical
lines and its code lines (blank and // lines excluded, as depgraph counts them).
Comments, strings and preprocessor lines are skipped; nothing is compiled, so a body
split across #if branches can leave the braces unbalanced, which is reported.

Usage:
  outline FILE_OR_DIR... [--min-lines N] [--json] [--out FILE]
  outline FILE --ranges 109-1060,1061-2136

  --min-lines N  list only declarations of at least N physical lines (default 1);
                 `outline src --min-lines 300` lists the functions over 300 lines
  --ranges R     size the planned pieces of a file instead of listing declarations:
                 code lines (embedded data apart) of each FIRST-LAST range, with a
                 warning for each declaration a range boundary cuts through. Members
                 are listed inside their class, so do not add up the table yourself
  --json         JSON (schema cpp-rust-outline/1) instead of the table
  --out FILE     write the JSON there
Exit: 0 listed, 2 usage or input error.";

const EXTENSIONS: [&str; 13] = [
    ".c", ".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp", ".hxx", ".h++", ".inc", ".ipp", ".tpp",
];

/// One declaration with a brace body.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entity {
    pub kind: &'static str,
    pub name: String,
    pub start: usize,
    pub end: usize,
    pub code: usize,
    /// Nesting inside classes; namespaces and `extern "C"` blocks do not count.
    pub depth: usize,
}

impl Entity {
    pub fn lines(&self) -> usize {
        self.end + 1 - self.start
    }
}

/// One file's outline.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Outline {
    pub lines: usize,
    pub code: usize,
    pub entities: Vec<Entity>,
    /// Code lines outside every top-level declaration: includes, using, prototypes.
    pub outside: usize,
    pub unbalanced: bool,
}

fn ident(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// Lines in a conditional branch other than the one followed: the first branch of each
/// `#if`/`#elif`/`#else` group, or the next one when the condition is `0`. Only one branch is
/// read so a body whose header differs per platform is not opened twice.
fn skipped_lines(text: &str) -> Vec<bool> {
    // (skipping this branch, some branch of the group was taken, the parent was skipping)
    let mut stack: Vec<(bool, bool, bool)> = Vec::new();
    let mut out = Vec::new();
    for line in text.split('\n') {
        let skipping = stack.last().is_some_and(|s| s.0);
        let t = line.trim_start();
        let directive = t.strip_prefix('#').map(|d| {
            let d = d.trim_start();
            let word: String = d.chars().take_while(|c| c.is_ascii_alphabetic()).collect();
            (word, d.trim_start_matches(|c: char| c.is_ascii_alphabetic()).trim())
        });
        match directive.as_ref().map(|(w, rest)| (w.as_str(), *rest)) {
            Some(("if" | "ifdef" | "ifndef", cond)) => {
                let zero = cond == "0";
                stack.push((skipping || zero, !zero, skipping));
                out.push(skipping);
            }
            Some(("elif" | "else", cond)) => {
                if let Some(top) = stack.last_mut() {
                    let take = !top.1 && !(cond == "0");
                    top.0 = top.2 || !take;
                    top.1 |= take;
                }
                out.push(true);
            }
            Some(("endif", _)) => {
                let parent = stack.pop().is_some_and(|s| s.2);
                out.push(parent);
            }
            _ => out.push(skipping),
        }
    }
    out
}

/// The text with comments, string and character literal contents, preprocessor lines and
/// conditional branches not followed replaced by spaces. Newlines and quote characters are
/// kept, so lines and columns match.
pub fn mask(text: &str) -> Vec<char> {
    let s: Vec<char> = text.chars().collect();
    let skipped = skipped_lines(text);
    let mut out = s.clone();
    let n = s.len();
    let blank = |out: &mut Vec<char>, a: usize, b: usize| {
        for c in out.iter_mut().take(b.min(n)).skip(a) {
            if *c != '\n' {
                *c = ' ';
            }
        }
    };
    let continued = |i: usize| s[i] == '\\' && (s.get(i + 1) == Some(&'\n') || (s.get(i + 1) == Some(&'\r') && s.get(i + 2) == Some(&'\n')));
    let starts: Vec<usize> = std::iter::once(0).chain(s.iter().enumerate().filter(|(_, c)| **c == '\n').map(|(k, _)| k + 1)).collect();
    let (mut i, mut line_start, mut number) = (0, true, false);
    while i < n {
        if (i == 0 || s[i - 1] == '\n') && skipped.get(starts.partition_point(|&p| p <= i) - 1).copied().unwrap_or(false) {
            let start = i;
            while i < n && s[i] != '\n' {
                i += 1;
            }
            blank(&mut out, start, i);
            (i, line_start, number) = (i + 1, true, false);
            continue;
        }
        let c = s[i];
        if c == '\n' {
            (line_start, number) = (true, false);
            i += 1;
            continue;
        }
        if number && !(ident(c) || c == '.' || c == '\'') {
            number = false;
        }
        if line_start && c == '#' {
            let start = i;
            while i < n && s[i] != '\n' {
                i += if continued(i) { if s[i + 1] == '\r' { 3 } else { 2 } } else { 1 };
            }
            blank(&mut out, start, i);
            continue;
        }
        if !c.is_whitespace() {
            line_start = false;
        }
        if c == '/' && s.get(i + 1) == Some(&'/') {
            let start = i;
            while i < n && s[i] != '\n' {
                i += 1;
            }
            blank(&mut out, start, i);
            continue;
        }
        if c == '/' && s.get(i + 1) == Some(&'*') {
            let start = i;
            i += 2;
            while i < n && !(s[i] == '*' && s.get(i + 1) == Some(&'/')) {
                i += 1;
            }
            i = (i + 2).min(n);
            blank(&mut out, start, i);
            continue;
        }
        if c == '"' {
            let mut t = i;
            while t > 0 && ident(s[t - 1]) {
                t -= 1;
            }
            let prefix: String = s[t..i].iter().collect();
            if matches!(prefix.as_str(), "R" | "u8R" | "uR" | "UR" | "LR") {
                let open = (i + 1..n).find(|&k| s[k] == '(' || s[k] == '\n').unwrap_or(n);
                let close: Vec<char> = std::iter::once(')').chain(s[i + 1..open].iter().copied()).chain(std::iter::once('"')).collect();
                let end = (open..n).find(|&k| s[k..].starts_with(&close)).map_or(n, |k| k + close.len());
                blank(&mut out, i + 1, end.saturating_sub(1));
                i = end;
                continue;
            }
        }
        if c == '"' || (c == '\'' && !number) {
            let start = i + 1;
            i += 1;
            while i < n && s[i] != c && s[i] != '\n' {
                i += if continued(i) { if s[i + 1] == '\r' { 3 } else { 2 } } else if s[i] == '\\' { 2 } else { 1 };
            }
            blank(&mut out, start, i.min(n));
            i += 1;
            continue;
        }
        if c.is_ascii_digit() && (i == 0 || !ident(s[i - 1])) {
            number = true;
        }
        i += 1;
    }
    out
}

/// The header with a leading `template <...>` removed.
fn without_template(header: &str) -> &str {
    let mut h = header.trim();
    while let Some(rest) = h.strip_prefix("template") {
        let rest = rest.trim_start();
        if !rest.starts_with('<') {
            break;
        }
        let mut depth = 0;
        let mut cut = rest.len();
        for (k, c) in rest.char_indices() {
            match c {
                '<' => depth += 1,
                '>' => {
                    depth -= 1;
                    if depth == 0 {
                        cut = k + 1;
                        break;
                    }
                }
                _ => {}
            }
        }
        h = rest[cut..].trim_start();
    }
    h
}

fn words(text: &str) -> Vec<&str> {
    text.split(|c: char| !(ident(c) || c == ':' || c == '~')).filter(|w| !w.is_empty()).collect()
}

/// Whether `text` has `ch` outside parentheses, brackets and angle brackets.
fn at_top(text: &str, ch: char) -> bool {
    let mut depth = 0i32;
    for c in text.chars() {
        match c {
            '(' | '[' => depth += 1,
            ')' | ']' => depth -= 1,
            _ if c == ch && depth == 0 => return true,
            _ => {}
        }
    }
    false
}

enum Body {
    /// Namespaces and `extern "C"` blocks: their declarations are listed at the same depth.
    Scope,
    /// A class body: its members are listed one level deeper.
    Members(usize),
    /// Skipped to its closing brace, at this nesting level.
    Skip(usize),
}

/// What a header before `{` declares: kind and name, or `None` for a transparent scope.
fn classify(header: &str) -> Option<(&'static str, String)> {
    let h = without_template(header);
    let w = words(h);
    if w.contains(&"namespace") && !h.contains('(') {
        return None;
    }
    if w.first() == Some(&"extern") && !h.contains('(') {
        return None;
    }
    let paren = h.find('(');
    if !h.contains("operator")
        && let Some(eq) = h.find('=').filter(|_| at_top(h, '='))
        && paren.is_none_or(|p| eq < p)
    {
        return Some(("data", name_before(&h[..eq])));
    }
    if let Some(at) = w.iter().position(|x| matches!(*x, "class" | "struct" | "union" | "enum")) {
        let kind = match w[at] {
            "class" => "class",
            "struct" => "struct",
            "union" => "union",
            _ => "enum",
        };
        let after: Vec<&str> = w[at + 1..]
            .iter()
            .copied()
            .filter(|x| !matches!(*x, "class" | "struct" | "final" | "alignas") && !x.starts_with("__") && !x.ends_with("_API"))
            .collect();
        let name = after.first().map_or("(anonymous)".to_string(), |n| n.trim_end_matches(':').to_string());
        let rest = h.split_once(&*name).map_or("", |(_, r)| r);
        if paren.is_none() || !rest.contains('(') {
            return Some((kind, if name.is_empty() { "(anonymous)".into() } else { name }));
        }
    }
    if let Some(p) = paren {
        let before = &h[..p];
        if before.trim_end().ends_with("operator") {
            return Some(("function", format!("{}()", name_before(before))));
        }
        if let Some(op) = before.find("operator") {
            let start = name_before(&before[..op]);
            let qualified = start.rsplit_once("::").map_or(String::new(), |(q, _)| format!("{q}::"));
            let joined = if start.ends_with("::") { start.clone() } else { qualified };
            return Some(("function", format!("{joined}{}", before[op..].trim())));
        }
        let name = name_before(before);
        if matches!(name.as_str(), "if" | "for" | "while" | "switch" | "catch" | "do" | "else") {
            return Some(("block", name));
        }
        return Some(("function", name));
    }
    let shown: String = h.split_whitespace().collect::<Vec<_>>().join(" ");
    Some(("other", shown.chars().take(40).collect()))
}

/// The qualified identifier at the end of `text`.
fn name_before(text: &str) -> String {
    let mut t = text.trim_end();
    while t.ends_with(']') {
        let Some(k) = t.rfind('[') else { break };
        t = t[..k].trim_end();
    }
    let start = t.rfind(|c: char| !(ident(c) || c == ':' || c == '~')).map_or(0, |k| k + t[k..].chars().next().map_or(1, char::len_utf8));
    let name = &t[start..];
    if name.is_empty() { "(anonymous)".to_string() } else { name.to_string() }
}

fn is_label(header: &str) -> bool {
    matches!(header.trim(), "public:" | "private:" | "protected:")
}

pub fn outline(text: &str) -> Outline {
    let masked = mask(text);
    let raw: Vec<&str> = text.split('\n').collect();
    let code_line: Vec<bool> = raw
        .iter()
        .map(|l| {
            let t = l.trim();
            !t.is_empty() && !t.starts_with("//")
        })
        .collect();
    let lines = if text.ends_with('\n') { raw.len() - 1 } else { raw.len() };
    let code_in = |a: usize, b: usize| code_line[a - 1..b.min(code_line.len())].iter().filter(|x| **x).count();

    let mut entities: Vec<Entity> = Vec::new();
    let mut stack: Vec<(Body, Option<usize>)> = vec![(Body::Scope, None)];
    let mut header = String::new();
    let mut header_line = 0;
    let mut line = 1;
    let depth_of = |stack: &[(Body, Option<usize>)]| match stack.last() {
        Some((Body::Members(d), _)) => *d,
        _ => stack.iter().rev().find_map(|(b, _)| if let Body::Members(d) = b { Some(*d) } else { None }).unwrap_or(0),
    };
    for &c in &masked {
        if c == '\n' {
            line += 1;
        }
        let top = stack.len() - 1;
        if let (Body::Skip(level), owner) = &mut stack[top] {
            match c {
                '{' => *level += 1,
                '}' => {
                    *level -= 1;
                    if *level == 0 {
                        if let Some(e) = owner.take() {
                            entities[e].end = line;
                        }
                        stack.pop();
                        header.clear();
                    }
                }
                _ => {}
            }
            continue;
        }
        match c {
            '{' => {
                let depth = depth_of(&stack);
                let start = if header.is_empty() { line } else { header_line };
                match classify(&header) {
                    None => stack.push((Body::Scope, None)),
                    Some((kind, name)) => {
                        entities.push(Entity { kind, name, start, end: line, code: 0, depth });
                        let at = entities.len() - 1;
                        if matches!(kind, "class" | "struct" | "union") {
                            stack.push((Body::Members(depth + 1), Some(at)));
                        } else {
                            stack.push((Body::Skip(1), Some(at)));
                        }
                    }
                }
                header.clear();
            }
            '}' => {
                if stack.len() > 1 {
                    if let (_, Some(e)) = stack.pop().unwrap() {
                        entities[e].end = line;
                    }
                }
                header.clear();
            }
            ';' => header.clear(),
            _ => {
                if header.is_empty() {
                    if c.is_whitespace() {
                        continue;
                    }
                    header_line = line;
                }
                header.push(if c.is_whitespace() { ' ' } else { c });
                if c == ':' && header.len() <= 12 && is_label(&header) {
                    header.clear();
                }
            }
        }
    }
    let unbalanced = stack.len() > 1;
    for (_, owner) in stack.iter().skip(1) {
        if let Some(e) = owner {
            entities[*e].end = lines.max(entities[*e].start);
        }
    }
    for e in &mut entities {
        e.code = code_in(e.start, e.end);
    }
    let mut covered = vec![false; code_line.len()];
    for e in entities.iter().filter(|e| e.depth == 0) {
        for c in covered.iter_mut().take(e.end.min(code_line.len())).skip(e.start - 1) {
            *c = true;
        }
    }
    let outside = code_line.iter().zip(&covered).filter(|(c, cov)| **c && !**cov).count();
    let code = code_line.iter().filter(|x| **x).count();
    Outline { lines, code, entities, outside, unbalanced }
}

fn files_of(inputs: &[String]) -> R<Vec<String>> {
    let mut out = Vec::new();
    for input in inputs {
        let p = Path::new(input);
        if p.is_dir() {
            let mut found: Vec<String> = walk_files(p, p)
                .into_iter()
                .filter(|f| EXTENSIONS.iter().any(|e| f.to_ascii_lowercase().ends_with(e)))
                .map(|f| rel_slash(&p.join(f), Path::new(".")))
                .collect();
            found.sort();
            out.extend(found);
        } else if p.is_file() {
            out.push(input.replace('\\', "/"));
        } else {
            return Err(bad_input(format!("{input}: no such file or directory")));
        }
    }
    Ok(out)
}

/// Code lines (blank and `//` lines excluded) of lines `a..=b`, 1-based.
fn code_lines(text: &str, a: usize, b: usize) -> usize {
    text.split('\n')
        .enumerate()
        .filter(|(k, l)| *k + 1 >= a && *k < b && !l.trim().is_empty() && !l.trim().starts_with("//"))
        .count()
}

fn parse_ranges(spec: Option<&str>) -> R<Vec<(usize, usize)>> {
    let Some(spec) = spec else { return Ok(Vec::new()) };
    spec.split(',')
        .map(|r| {
            let (a, b) = r.trim().split_once('-').ok_or_else(|| bad_input(format!("--ranges: {r:?} is not FIRST-LAST")))?;
            let (a, b): (usize, usize) = (
                a.trim().parse().map_err(|_| bad_input(format!("--ranges: {r:?}")))?,
                b.trim().parse().map_err(|_| bad_input(format!("--ranges: {r:?}")))?,
            );
            if a == 0 || b < a {
                return Err(bad_input(format!("--ranges: {r:?} must be 1-based and ascending")));
            }
            Ok((a, b))
        })
        .collect()
}

pub fn main(argv: &[String]) -> R<i32> {
    let spec = [("--min-lines", Kind::Value), ("--json", Kind::Flag), ("--out", Kind::Value), ("--ranges", Kind::Value)];
    let a = Args::parse(argv, &spec)?;
    if a.positionals.is_empty() {
        return usage("give one or more files or directories");
    }
    let min: usize = a.num("--min-lines", 1)?;
    let ranges = parse_ranges(a.get("--ranges"))?;
    let mut files = Vec::new();
    let mut table = String::new();
    for path in files_of(&a.positionals)? {
        let text = read_text(&path).map_err(|e| bad_input(format!("{path}: {e}")))?;
        let o = outline(&text);
        let shown: Vec<&Entity> = o.entities.iter().filter(|e| e.lines() >= min).collect();
        if min > 1 && shown.is_empty() && ranges.is_empty() {
            continue;
        }
        let listed: Vec<&Entity> = if ranges.is_empty() { shown.clone() } else { Vec::new() };
        table.push_str(&format!(
            "{path}  lines {}  code {}  declarations {}  outside {}{}\n",
            o.lines,
            o.code,
            o.entities.len(),
            o.outside,
            if o.unbalanced { "  warning: unbalanced braces" } else { "" }
        ));
        for e in &listed {
            let span = format!("{}-{}", e.start, e.end);
            table.push_str(&format!(
                "  {:<9} {:>13} {:>6} {:>6}  {}{}\n",
                e.kind,
                span,
                e.lines(),
                e.code,
                "  ".repeat(e.depth),
                e.name
            ));
        }
        let mut measured = Vec::new();
        for (a, b) in &ranges {
            if *a > o.lines {
                return Err(bad_input(format!("--ranges: {a}-{b} starts after the end of {path} ({} lines)", o.lines)));
            }
            let (a, b) = (*a, (*b).min(o.lines));
            let code = code_lines(&text, a, b);
            let data: usize = o
                .entities
                .iter()
                .filter(|e| e.kind == "data" && e.start >= a && e.end <= b)
                .map(|e| e.code)
                .sum();
            let inside = o.entities.iter().filter(|e| e.start >= a && e.end <= b).count();
            let cuts: Vec<String> = o
                .entities
                .iter()
                .filter(|e| (e.start < a && e.end >= a) || (e.start <= b && e.end > b))
                .filter(|e| !(e.start < a && e.end > b))
                .map(|e| format!("{} {} {}-{}", e.kind, e.name, e.start, e.end))
                .collect();
            table.push_str(&format!(
                "  range {:>13}  lines {}  code {}  data {}  declarations {}\n",
                format!("{a}-{b}"),
                b + 1 - a,
                code - data,
                data,
                inside
            ));
            for cut in &cuts {
                table.push_str(&format!("    warning: the range boundary cuts through {cut}\n"));
            }
            measured.push(json!({"start": a, "end": b, "code": code - data, "data": data, "declarations": inside, "cuts": cuts}));
        }
        files.push(json!({
            "path": path,
            "lines": o.lines,
            "code": o.code,
            "outside": o.outside,
            "unbalanced": o.unbalanced,
            "ranges": measured,
            "declarations": shown.iter().map(|e| json!({
                "kind": e.kind, "name": e.name, "start": e.start, "end": e.end,
                "lines": e.lines(), "code": e.code, "depth": e.depth,
            })).collect::<Vec<Value>>(),
        }));
    }
    let doc = json!({"schema": "cpp-rust-outline/1", "minLines": min, "files": files});
    if let Some(out) = a.get("--out") {
        write_json(out, &doc)?;
    }
    if a.flag("--json") {
        println!("{}", pretty(&doc));
    } else if a.get("--out").is_none() || !table.is_empty() {
        print!("{table}");
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names(o: &Outline) -> Vec<(&'static str, &str, usize, usize, usize)> {
        o.entities.iter().map(|e| (e.kind, e.name.as_str(), e.start, e.end, e.depth)).collect()
    }

    #[test]
    fn functions_classes_and_data_with_spans() {
        let text = "\
#include <x.h>
// void commented() {}
namespace a {
static const int table[] = {
  1, 2, 3 };
class Renderer final : public Base {
public:
  Renderer(int x) : x_(x) { }
  int draw(const char* s) const {
    return s[0] == '{' ? 1 : 0;
  }
private:
  int x_;
};
}  // namespace a
int Renderer::count(int a, int b = 2) {
  const char* t = \"}\";
  return a + b;
}
";
        let o = outline(text);
        assert_eq!(
            names(&o),
            [
                ("data", "table", 4, 5, 0),
                ("class", "Renderer", 6, 14, 0),
                ("function", "Renderer", 8, 8, 1),
                ("function", "draw", 9, 11, 1),
                ("function", "Renderer::count", 16, 19, 0),
            ]
        );
        assert!(!o.unbalanced);
        assert_eq!(o.entities[1].code, 9);
        assert_eq!(o.outside, 3, "the include and the namespace's two lines");
    }

    #[test]
    fn literals_comments_and_preprocessor_do_not_move_braces() {
        let text = "\
#define OPEN {
void f() {
  /* } */ auto r = R\"x(})x\";
  char c = '}';
  int n = 1'000;
}
extern \"C\" {
struct node *make(int v) {
  return 0;
}
}
enum class Color : int { Red, Green };
auto g = [](int v) { return v; };
bool operator==(const A& x, const A& y) { return true; }
";
        let o = outline(text);
        assert_eq!(
            names(&o),
            [
                ("function", "f", 2, 6, 0),
                ("function", "make", 8, 10, 0),
                ("enum", "Color", 12, 12, 0),
                ("data", "g", 13, 13, 0),
                ("function", "operator==", 14, 14, 0),
            ]
        );
        assert!(!o.unbalanced);
    }

    #[test]
    fn only_the_followed_conditional_branch_opens_braces() {
        let text = "\
void f() {
#ifdef _WIN32
  for (auto n : { L\"A\" }) {
#else
  for (auto n : { \"A\" }) {
#endif
    use(n);
  }
}
#if 0
void dead() {

#else
void live() {
#endif
}
";
        let o = outline(text);
        assert_eq!(names(&o), [("function", "f", 1, 9, 0), ("function", "live", 14, 16, 0)]);
        assert!(!o.unbalanced);
    }

    #[test]
    fn a_body_fragment_is_a_block_not_a_function() {
        let o = outline("while (more()) {\n  step();\n}\n");
        assert_eq!(names(&o), [("block", "while", 1, 3, 0)]);
    }

    #[test]
    fn a_string_continued_on_a_crlf_line_keeps_its_braces() {
        let o = outline("const char* t = \"{ \\\r\n}}\";\r\nvoid f() {\r\n}\r\n");
        assert_eq!(names(&o), [("function", "f", 3, 4, 0)]);
        assert!(!o.unbalanced);
    }

    #[test]
    fn unbalanced_braces_are_reported() {
        let o = outline("void f() {\n#ifdef X\n}\n#endif\nvoid g() {\n");
        assert!(o.unbalanced);
    }
}
