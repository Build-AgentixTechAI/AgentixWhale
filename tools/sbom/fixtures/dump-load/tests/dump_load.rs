//! 02#24, D-IMP-137 (2): syntect 5.3.0's bundled dumps load with the B1 path patch (bincode replaced by
//! serde-wincode) exactly as with the crates.io 5.3.0, and a dump written by either crate loads in the other.
//!
//! "Exactly" here means every syntax (name, extensions, scope), every theme (its Debug form), and the highlighted
//! spans of a fixed set of lines for every syntax under every theme. Highlighting a line materialises that
//! syntax's lazy contexts, so every syntax's inner dump is read too, not only the outer set.

use std::collections::BTreeMap;

const LINES: &[&str] = &[
    "fn main() { let x: u32 = 1; println!(\"{}\", x); } // comment\n",
    "def f(x):\n",
    "    return [x, 'y', \"z\"]  # comment\n",
    "<div class=\"a\" id='b'>text &amp; more</div>\n",
    "SELECT a, b FROM t WHERE c = 1 AND d LIKE '%x%';\n",
    "# Heading with `code` and **bold**\n",
    "{\"key\": [1, 2.5, true, null], \"s\": \"\\u00e9\"}\n",
    "#include <stdio.h>\n",
    "int main(void) { /* block */ return 0; }\n",
    "const f = async (a, b) => { await g(`t ${a}`); };\n",
    "x=1; y=$(echo \"$x\") && [ -n \"$y\" ] || exit 2\n",
    "key = \"value\" # toml\n",
    "  - item: {a: 1}\n",
];

fn stock_spans(set: &stock::parsing::SyntaxSet, themes: &stock::highlighting::ThemeSet) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    for (theme_name, theme) in &themes.themes {
        for syntax in set.syntaxes() {
            let mut lines = stock::easy::HighlightLines::new(syntax, theme);
            let mut text = String::new();
            for line in LINES {
                let spans = lines.highlight_line(line, set).expect("stock highlight");
                text.push_str(&format!("{spans:?}\n"));
            }
            out.insert(format!("{theme_name} / {}", syntax.name), text);
        }
    }
    out
}

fn patched_spans(
    set: &patched::parsing::SyntaxSet,
    themes: &patched::highlighting::ThemeSet,
) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    for (theme_name, theme) in &themes.themes {
        for syntax in set.syntaxes() {
            let mut lines = patched::easy::HighlightLines::new(syntax, theme);
            let mut text = String::new();
            for line in LINES {
                let spans = lines.highlight_line(line, set).expect("patched highlight");
                text.push_str(&format!("{spans:?}\n"));
            }
            out.insert(format!("{theme_name} / {}", syntax.name), text);
        }
    }
    out
}

fn stock_syntaxes(set: &stock::parsing::SyntaxSet) -> Vec<String> {
    set.syntaxes().iter().map(|s| format!("{} {:?} {:?}", s.name, s.file_extensions, s.scope)).collect()
}

fn patched_syntaxes(set: &patched::parsing::SyntaxSet) -> Vec<String> {
    set.syntaxes().iter().map(|s| format!("{} {:?} {:?}", s.name, s.file_extensions, s.scope)).collect()
}

fn stock_themes(themes: &stock::highlighting::ThemeSet) -> Vec<String> {
    themes.themes.iter().map(|(name, theme)| format!("{name} {theme:?}")).collect()
}

fn patched_themes(themes: &patched::highlighting::ThemeSet) -> Vec<String> {
    themes.themes.iter().map(|(name, theme)| format!("{name} {theme:?}")).collect()
}

#[test]
fn the_bundled_dumps_load_the_same_with_the_patch() {
    let stock_set = stock::parsing::SyntaxSet::load_defaults_newlines();
    let patched_set = patched::parsing::SyntaxSet::load_defaults_newlines();
    let stock_theme_set = stock::highlighting::ThemeSet::load_defaults();
    let patched_theme_set = patched::highlighting::ThemeSet::load_defaults();

    let syntaxes = stock_syntaxes(&stock_set);
    assert!(syntaxes.len() > 50, "only {} syntaxes in the stock set", syntaxes.len());
    assert_eq!(syntaxes, patched_syntaxes(&patched_set));
    let themes = stock_themes(&stock_theme_set);
    assert!(themes.len() >= 5, "only {} stock themes", themes.len());
    assert_eq!(themes, patched_themes(&patched_theme_set));

    let expected = stock_spans(&stock_set, &stock_theme_set);
    let actual = patched_spans(&patched_set, &patched_theme_set);
    assert_eq!(expected.len(), actual.len());
    for (key, text) in &expected {
        assert_eq!(Some(text), actual.get(key), "highlighting differs for {key}");
    }
    println!("dump-load: {} syntaxes, {} themes, {} highlighted pairs equal", syntaxes.len(), themes.len(),
             expected.len());
}

#[test]
fn a_dump_written_by_either_crate_loads_in_the_other() {
    let stock_set = stock::parsing::SyntaxSet::load_defaults_newlines();
    let patched_set = patched::parsing::SyntaxSet::load_defaults_newlines();
    let stock_theme_set = stock::highlighting::ThemeSet::load_defaults();
    let patched_theme_set = patched::highlighting::ThemeSet::load_defaults();

    let mut from_patched = Vec::new();
    patched::dumps::dump_to_writer(&patched_set, &mut from_patched).expect("patched dump");
    let mut from_stock = Vec::new();
    stock::dumps::dump_to_writer(&stock_set, &mut from_stock).expect("stock dump");

    let stock_reads: stock::parsing::SyntaxSet = stock::dumps::from_reader(&from_patched[..]).expect("stock reads patched");
    let patched_reads: patched::parsing::SyntaxSet =
        patched::dumps::from_reader(&from_stock[..]).expect("patched reads stock");
    assert_eq!(stock_syntaxes(&stock_set), stock_syntaxes(&stock_reads));
    assert_eq!(stock_syntaxes(&stock_set), patched_syntaxes(&patched_reads));
    assert_eq!(stock_spans(&stock_set, &stock_theme_set), stock_spans(&stock_reads, &stock_theme_set));
    assert_eq!(stock_spans(&stock_set, &stock_theme_set), patched_spans(&patched_reads, &patched_theme_set));
    println!("dump-load: cross-read dumps of {} and {} bytes", from_patched.len(), from_stock.len());
}
