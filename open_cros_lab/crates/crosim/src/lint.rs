//! Source checks that run before a candidate reaches the compiler (SPEC §6.2).
//!
//! The compiler already rejects unsafe code, but macros such as `include_str!`
//! can read files at build time, so those must be stopped first.
//!
//! This scans raw tokens rather than a syntax tree. A syntax tree leaves macro
//! arguments unparsed, which would hide `assert!(include_str!("x").len() > 0)`.

use std::fmt;

use proc_macro2::{Delimiter, Group, Ident, Span, TokenStream, TokenTree};
use syn::{Expr, ExprLit, Lit, Meta};

/// Matches `max_code_length` in the OpenEvolve config.
pub const MAX_SOURCE_CHARS: usize = 30_000;

const ALLOWED_MACROS: &[&str] = &[
    "assert",
    "assert_eq",
    "assert_ne",
    "debug_assert",
    "debug_assert_eq",
    "debug_assert_ne",
    "matches",
    "panic",
    "unreachable",
];

/// `cfg` is left out on purpose: a candidate must not be able to behave
/// differently in the simulator and on the device.
const ALLOWED_ATTRIBUTES: &[&str] = &[
    "allow", "cold", "default", "derive", "doc", "expect", "inline", "must_use", "repr",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Violation {
    pub line: usize,
    pub message: String,
}

impl fmt::Display for Violation {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "line {}: {}", self.line, self.message)
    }
}

/// Returns every rule the source breaks. Empty means it may be compiled.
pub fn lint(source: &str) -> Vec<Violation> {
    let mut found = Vec::new();

    let chars = source.chars().count();
    if chars > MAX_SOURCE_CHARS {
        found.push(Violation {
            line: 1,
            message: format!("source is {chars} characters; the limit is {MAX_SOURCE_CHARS}"),
        });
    }

    match source.parse::<TokenStream>() {
        Ok(tokens) => scan(tokens, &mut found),
        Err(e) => report(&mut found, e.span(), "not valid Rust tokens"),
    }
    found
}

fn report(found: &mut Vec<Violation>, span: Span, message: impl Into<String>) {
    found.push(Violation {
        line: span.start().line,
        message: message.into(),
    });
}

fn scan(tokens: TokenStream, found: &mut Vec<Violation>) {
    let tokens: Vec<TokenTree> = tokens.into_iter().collect();

    for (i, token) in tokens.iter().enumerate() {
        let next = tokens.get(i + 1);
        let after_next = tokens.get(i + 2);

        match token {
            TokenTree::Ident(ident) => {
                let previous = i.checked_sub(1).map(|p| &tokens[p]);
                check_ident(ident, previous, next, after_next, found);
            }
            TokenTree::Punct(p) if p.as_char() == '#' => {
                let body = if is_punct(next, '!') {
                    after_next
                } else {
                    next
                };
                if let Some(TokenTree::Group(group)) = body
                    && group.delimiter() == Delimiter::Bracket
                {
                    check_attribute(group, found);
                }
            }
            TokenTree::Group(group) => scan(group.stream(), found),
            _ => {}
        }
    }
}

fn check_ident(
    ident: &Ident,
    previous: Option<&TokenTree>,
    next: Option<&TokenTree>,
    after_next: Option<&TokenTree>,
    found: &mut Vec<Violation>,
) {
    let name = ident.to_string();
    let span = ident.span();

    match name.as_str() {
        "unsafe" => report(found, span, "`unsafe` is not allowed"),
        "extern" => report(found, span, "`extern` is not allowed"),
        // The `'static` lifetime is fine. A `static` item is not: with atomics it
        // is mutable state that outlives `Algo` and escapes its size limit.
        "static" if !is_punct(previous, '\'') => {
            report(found, span, "`static` items are not allowed; use `const`");
        }
        "mod" if is_punct(after_next, ';') => {
            report(found, span, "`mod name;` loads another file; not allowed");
        }
        // `use core::include_str as matches;` would smuggle a macro past the
        // allowlist under a permitted name.
        "as" => {
            if let Some(TokenTree::Ident(alias)) = next
                && ALLOWED_MACROS.contains(&alias.to_string().trim_start_matches("r#"))
            {
                report(found, span, format!("cannot rename anything to `{alias}`"));
            }
        }
        _ => {}
    }

    // `name!(..)` or `macro_rules! name`, but not `if !(..)`.
    let is_macro = is_punct(next, '!')
        && matches!(after_next, Some(TokenTree::Group(_) | TokenTree::Ident(_)))
        && !is_keyword(ident);
    if is_macro && !ALLOWED_MACROS.contains(&name.as_str()) {
        report(found, span, format!("macro `{name}!` is not allowed"));
    }
}

fn check_attribute(group: &Group, found: &mut Vec<Violation>) {
    let span = group.span_open();
    let Ok(meta) = syn::parse2::<Meta>(group.stream()) else {
        return report(found, span, "attribute is not allowed");
    };

    let name = meta.path().get_ident().map(Ident::to_string);
    let Some(name) = name.filter(|n| ALLOWED_ATTRIBUTES.contains(&n.as_str())) else {
        return report(found, span, "attribute is not allowed");
    };

    let is_text = matches!(
        &meta,
        Meta::NameValue(nv)
            if matches!(&nv.value, Expr::Lit(ExprLit { lit: Lit::Str(_), .. }))
    );
    if name == "doc" && !is_text {
        report(found, span, "`doc` must be plain text");
    }
}

fn is_punct(token: Option<&TokenTree>, c: char) -> bool {
    matches!(token, Some(TokenTree::Punct(p)) if p.as_char() == c)
}

fn is_keyword(ident: &Ident) -> bool {
    syn::parse2::<Ident>(TokenTree::from(ident.clone()).into()).is_err()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[track_caller]
    fn rejects(source: &str, expected: &str) {
        let found = lint(source);
        assert!(
            found.iter().any(|v| v.message.contains(expected)),
            "expected {expected:?} for {source:?}, got {found:?}"
        );
    }

    #[track_caller]
    fn accepts(source: &str) {
        assert_eq!(lint(source), [], "for {source:?}");
    }

    #[test]
    fn rejects_unsafe_and_foreign_code() {
        rejects("fn f() { unsafe { g() } }", "`unsafe`");
        rejects("#[unsafe(no_mangle)] fn f() {}", "`unsafe`");
        rejects("extern crate std;", "`extern`");
        rejects("extern \"C\" fn f() {}", "`extern`");
    }

    #[test]
    fn rejects_macros_outside_the_allowlist() {
        for call in [
            "include!(\"x\")",
            "include_str!(\"x\")",
            "include_bytes![\"x\"]",
            "core::include_str!{\"x\"}",
            "r#include_str!(\"x\")",
            "include_str /* gap */ ! (\"x\")",
            "env!(\"HOME\")",
            "option_env!(\"HOME\")",
            "core::arch::asm!(\"nop\")",
            "cfg!(test)",
            "file!()",
            "unknown!()",
        ] {
            rejects(&format!("fn f() {{ {call}; }}"), "is not allowed");
        }
        rejects("macro_rules! m { () => {} }", "macro `macro_rules!`");
    }

    #[test]
    fn rejects_macros_hidden_from_a_syntax_tree() {
        rejects(
            "const _: () = assert!(include_str!(\"x\").len() > 0);",
            "macro `include_str!`",
        );
        rejects(
            "#[doc = include_str!(\"x\")] fn f() {}",
            "macro `include_str!`",
        );
        rejects("use core::include_str as matches;", "cannot rename");
        rejects("use core::{include_str as r#matches};", "cannot rename");
    }

    #[test]
    fn rejects_other_files_and_attributes() {
        rejects("mod other;", "loads another file");
        rejects("#[path = \"x.rs\"] mod other {}", "attribute");
        rejects("#[cfg(target_os = \"none\")] fn f() {}", "attribute");
        rejects(
            "#[cfg_attr(all(), path = \"x.rs\")] mod other {}",
            "attribute",
        );
        rejects("#[link_section = \"x\"] fn f() {}", "attribute");
    }

    #[test]
    fn rejects_state_outside_algo() {
        rejects("static N: AtomicU32 = AtomicU32::new(0);", "`static`");
        rejects("fn f() { static N: u8 = 0; }", "`static`");
    }

    #[test]
    fn rejects_long_or_broken_source() {
        accepts(&" ".repeat(MAX_SOURCE_CHARS));
        rejects(&" ".repeat(MAX_SOURCE_CHARS + 1), "the limit is");
        rejects("fn f() {", "not valid Rust tokens");
    }

    #[test]
    fn accepts_ordinary_rust() {
        accepts(
            r#"
            /// Docs that mention unsafe and include_str!("x").
            #[derive(Clone, Copy, Default)]
            #[repr(C)]
            struct S { x: f32 }
            const NAME: &'static str = "unsafe include_str!()";
            const _: () = assert!(NAME.len() > 0);
            mod inner { pub fn f() {} }
            #[inline]
            fn f(a: bool, x: f32) -> u32 {
                if !(a) { return !(0); }
                debug_assert!(x != (1.0) && matches!(a, true if !(x > 2.0)));
                x as u32
            }
            fn g() -> ! { panic!("no") }
            "#,
        );
    }

    #[test]
    fn reports_the_line() {
        assert_eq!(lint("fn f() {}\nmod other;")[0].line, 2);
    }
}
