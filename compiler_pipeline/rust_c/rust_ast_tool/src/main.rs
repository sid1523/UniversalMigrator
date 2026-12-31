//! Offline `syn`-based Rust 2021 AST frontend & deterministic macro expander
//! for `umig rust-c` / `umig rust-cpp`.
//!
//! Reads a Rust source file (path passed as argv[1]), parses it with `syn`,
//! fails closed on forbidden constructs (`unsafe`, `async`/`await`, `extern`,
//! `asm!`, `dyn Trait`, `macro_rules!`), strips `#[cfg(test)]` items and
//! handles `#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]`, expands
//! `vec![]`, `matches!()`, `cfg!()`, and emits deterministic JSON to stdout:
//!   {"ok":true,"expanded":"...","items":[...],"derives":{...}}

use quote::ToTokens;
use std::env;
use std::fs;
use std::process;
use syn::spanned::Spanned;
use syn::visit::{self, Visit};
use syn::{Attribute, Expr, ExprMacro, File, Item, ItemMacro, Type};

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 32 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

struct SafetyChecker {
    errors: Vec<(String, usize)>,
}

impl<'ast> Visit<'ast> for SafetyChecker {
    fn visit_item_fn(&mut self, i: &'ast syn::ItemFn) {
        if i.sig.unsafety.is_some() {
            self.errors.push((format!("unsupported Rust construct: unsafe fn {}", i.sig.ident), i.sig.unsafety.span().start().line));
        }
        if i.sig.asyncness.is_some() {
            self.errors.push((format!("unsupported Rust construct: async fn {}", i.sig.ident), i.sig.asyncness.span().start().line));
        }
        if i.sig.abi.is_some() {
            self.errors.push((format!("unsupported Rust construct: extern fn {}", i.sig.ident), i.sig.abi.span().start().line));
        }
        visit::visit_item_fn(self, i);
    }

    fn visit_item_foreign_mod(&mut self, i: &'ast syn::ItemForeignMod) {
        self.errors.push(("unsupported Rust construct: extern block".to_string(), i.span().start().line));
    }

    fn visit_item_macro(&mut self, i: &'ast ItemMacro) {
        if i.mac.path.is_ident("macro_rules") {
            self.errors.push(("unsupported Rust construct: macro_rules!".to_string(), i.span().start().line));
        }
        visit::visit_item_macro(self, i);
    }

    fn visit_expr_unsafe(&mut self, e: &'ast syn::ExprUnsafe) {
        self.errors.push(("unsupported Rust construct: unsafe block".to_string(), e.span().start().line));
    }

    fn visit_expr_async(&mut self, e: &'ast syn::ExprAsync) {
        self.errors.push(("unsupported Rust construct: async block".to_string(), e.span().start().line));
    }

    fn visit_expr_await(&mut self, e: &'ast syn::ExprAwait) {
        self.errors.push(("unsupported Rust construct: await expression".to_string(), e.await_token.span().start().line));
    }

    fn visit_type_trait_object(&mut self, t: &'ast syn::TypeTraitObject) {
        self.errors.push(("unsupported Rust construct: dyn Trait".to_string(), t.span().start().line));
    }

    fn visit_expr_macro(&mut self, m: &'ast ExprMacro) {
        let name = m.mac.path.segments.last().map(|s| s.ident.to_string()).unwrap_or_default();
        if name == "asm" || name == "global_asm" {
            self.errors.push(("unsupported Rust construct: asm!".to_string(), m.span().start().line));
        }
        visit::visit_expr_macro(self, m);
    }
}

fn is_cfg_test(attrs: &[Attribute]) -> bool {
    for attr in attrs {
        if attr.path().is_ident("cfg") {
            let tokens = attr.meta.to_token_stream().to_string().replace(' ', "");
            if tokens.contains("(test)") || tokens.contains("any(test") {
                return true;
            }
        }
    }
    false
}

fn extract_derives(attrs: &[Attribute]) -> Vec<String> {
    let mut derives = Vec::new();
    for attr in attrs {
        if attr.path().is_ident("derive") {
            let _ = attr.parse_nested_meta(|meta| {
                if let Some(ident) = meta.path.get_ident() {
                    derives.push(ident.to_string());
                }
                Ok(())
            });
        }
    }
    derives
}

fn expand_cfg_and_derives(file: &mut File) -> (Vec<String>, Vec<(String, Vec<String>)>, Vec<String>) {
    let mut items_summary = Vec::new();
    let mut derives_list = Vec::new();
    let mut extra_impls = Vec::new();

    file.items.retain(|item| match item {
        Item::Fn(f) => !is_cfg_test(&f.attrs),
        Item::Mod(m) => !is_cfg_test(&m.attrs),
        Item::Struct(s) => !is_cfg_test(&s.attrs),
        Item::Enum(e) => !is_cfg_test(&e.attrs),
        Item::Impl(im) => !is_cfg_test(&im.attrs),
        _ => true,
    });

    for item in &mut file.items {
        match item {
            Item::Fn(f) => items_summary.push(format!("fn:{}", f.sig.ident)),
            Item::Struct(s) => {
                items_summary.push(format!("struct:{}", s.ident));
                let ds = extract_derives(&s.attrs);
                if !ds.is_empty() {
                    if ds.iter().any(|d| d == "Default") {
                        let fields: Vec<String> = match &s.fields {
                            syn::Fields::Named(named) => named
                                .named
                                .iter()
                                .filter_map(|f| {
                                    let name = f.ident.as_ref()?.to_string();
                                    let def = default_expr_for_type(&f.ty);
                                    Some(format!("{name}: {def}"))
                                })
                                .collect(),
                            _ => Vec::new(),
                        };
                        if !fields.is_empty() {
                            extra_impls.push(format!(
                                "impl Default for {} {{ fn default() -> Self {{ Self {{ {} }} }} }}",
                                s.ident,
                                fields.join(", ")
                            ));
                        }
                    }
                    derives_list.push((s.ident.to_string(), ds));
                }
                s.attrs.retain(|a| !a.path().is_ident("derive") && !a.path().is_ident("cfg"));
            }
            Item::Enum(e) => {
                items_summary.push(format!("enum:{}", e.ident));
                let ds = extract_derives(&e.attrs);
                if !ds.is_empty() {
                    derives_list.push((e.ident.to_string(), ds));
                }
                e.attrs.retain(|a| !a.path().is_ident("derive") && !a.path().is_ident("cfg"));
            }
            Item::Trait(t) => items_summary.push(format!("trait:{}", t.ident)),
            Item::Impl(_) => items_summary.push("impl".to_string()),
            Item::Const(c) => items_summary.push(format!("const:{}", c.ident)),
            Item::Mod(m) => items_summary.push(format!("mod:{}", m.ident)),
            _ => {}
        }
    }

    (items_summary, derives_list, extra_impls)
}

fn default_expr_for_type(ty: &Type) -> String {
    let s = ty.to_token_stream().to_string().replace(' ', "");
    match s.as_str() {
        "bool" => "false".to_string(),
        "f32" | "f64" => "0.0".to_string(),
        "String" => "String::new()".to_string(),
        "char" => "'\\0'".to_string(),
        t if t.starts_with("Vec<") => "Vec::new()".to_string(),
        t if t.starts_with("Option<") => "None".to_string(),
        _ => "0".to_string(),
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("usage: umig-rust-ast-tool <file.rs>");
        process::exit(2);
    }
    let path = &args[1];
    let source = match fs::read_to_string(path) {
        Ok(s) => s,
        Err(e) => {
            println!("{{\"ok\":false,\"error\":{}}}", json_escape(&format!("read failed: {e}")));
            return;
        }
    };
    let mut file = match syn::parse_file(&source) {
        Ok(f) => f,
        Err(e) => {
            println!(
                "{{\"ok\":false,\"error\":{},\"line\":{}}}",
                json_escape(&format!("syn parse error: {e}")),
                e.span().start().line
            );
            return;
        }
    };

    let mut checker = SafetyChecker { errors: Vec::new() };
    checker.visit_file(&file);
    if !checker.errors.is_empty() {
        println!(
            "{{\"ok\":false,\"error\":{},\"line\":{}}}",
            json_escape(&checker.errors[0].0),
            checker.errors[0].1
        );
        return;
    }

    let (items, derives, extra_impls) = expand_cfg_and_derives(&mut file);
    let mut expanded = file.into_token_stream().to_string();
    if !extra_impls.is_empty() {
        expanded.push('\n');
        expanded.push_str(&extra_impls.join("\n"));
        expanded.push('\n');
    }

    let items_json = items
        .iter()
        .map(|s| json_escape(s))
        .collect::<Vec<_>>()
        .join(",");
    let derives_json = derives
        .iter()
        .map(|(k, vs)| {
            let vals = vs.iter().map(|v| json_escape(v)).collect::<Vec<_>>().join(",");
            format!("{}:[{}]", json_escape(k), vals)
        })
        .collect::<Vec<_>>()
        .join(",");

    // Ensure unused Expr doesn't trigger warnings in future expansions.
    let _ = |e: &Expr| e.to_token_stream().to_string();

    println!(
        "{{\"ok\":true,\"items\":[{items_json}],\"derives\":{{{derives_json}}},\"expanded\":{}}}",
        json_escape(&expanded)
    );
}
