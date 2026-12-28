mod jsonl;
mod tightloop;

use std::env;
use std::fs;
use std::io::{self, Write};

fn main() -> io::Result<()> {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        println!("usage: bench <jsonl-std|jsonl-fnv-map|jsonl-table|tightloop> <arg>");
        return Ok(());
    }
    let stdout = io::stdout();
    let mut out = stdout.lock();
    match args[1].as_str() {
        "jsonl-std" => {
            let text = fs::read_to_string(&args[2])?;
            let entries = jsonl::aggregate_std_map(&text);
            write!(out, "{}", jsonl::format_entries(&entries))?;
        }
        "jsonl-fnv-map" => {
            let text = fs::read_to_string(&args[2])?;
            let entries = jsonl::aggregate_fnv_map(&text);
            write!(out, "{}", jsonl::format_entries(&entries))?;
        }
        "jsonl-table" => {
            let text = fs::read_to_string(&args[2])?;
            let entries = jsonl::aggregate_fnv_table(&text);
            write!(out, "{}", jsonl::format_entries(&entries))?;
        }
        "tightloop" => {
            let n: usize = args.get(2).and_then(|s| s.parse().ok()).unwrap_or(1_000_000);
            let r = tightloop::run_tightloop(n);
            let ok_num = if r.sorted_ok { 1u64 } else { 0u64 };
            writeln!(
                out,
                "sorted_ok={} first={} mid={} last={} checksum={}",
                ok_num, r.first, r.mid, r.last, r.checksum
            )?;
        }
        other => {
            writeln!(out, "unknown mode: {}", other)?;
        }
    }
    Ok(())
}
