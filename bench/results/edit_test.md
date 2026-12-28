| Command | Mean Wall Time [ms] | Change | Factor |
|:---|---:|---:|:---|
| `Kova unique edit m10 + kova test (all 100)` | 32.7 ± 7.8 |  |  |
| `Kova unique edit m10 + kova test src/m10` | 32.3 ± 7.7 | -1.1% |  |
| `Rust unique edit m10 + cargo test (all 100)` | 755.5 ± 101.0 | +2212.9% | (23.1x slower) |
| `Rust unique edit m10 + cargo test m10::` | 741.0 ± 95.5 | +2168.7% | (22.7x slower) |
