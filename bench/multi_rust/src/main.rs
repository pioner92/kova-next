pub mod m01;
pub mod m02;
pub mod m03;
pub mod m04;
pub mod m05;
pub mod m06;
pub mod m07;
pub mod m08;
pub mod m09;
pub mod m10;
pub mod m11;
pub mod m12;
pub mod m13;
pub mod m14;
pub mod m15;
pub mod m16;
pub mod m17;
pub mod m18;
pub mod m19;
pub mod m20;

pub fn run_all(seed: u64) -> u64 {
    let mut acc = seed;
    acc ^= m01::step_m01(acc.wrapping_add(1), 16);
    acc ^= m02::step_m02(acc.wrapping_add(2), 16);
    acc ^= m03::step_m03(acc.wrapping_add(3), 16);
    acc ^= m04::step_m04(acc.wrapping_add(4), 16);
    acc ^= m05::step_m05(acc.wrapping_add(5), 16);
    acc ^= m06::step_m06(acc.wrapping_add(6), 16);
    acc ^= m07::step_m07(acc.wrapping_add(7), 16);
    acc ^= m08::step_m08(acc.wrapping_add(8), 16);
    acc ^= m09::step_m09(acc.wrapping_add(9), 16);
    acc ^= m10::step_m10(acc.wrapping_add(10), 16);
    acc ^= m11::step_m11(acc.wrapping_add(11), 16);
    acc ^= m12::step_m12(acc.wrapping_add(12), 16);
    acc ^= m13::step_m13(acc.wrapping_add(13), 16);
    acc ^= m14::step_m14(acc.wrapping_add(14), 16);
    acc ^= m15::step_m15(acc.wrapping_add(15), 16);
    acc ^= m16::step_m16(acc.wrapping_add(16), 16);
    acc ^= m17::step_m17(acc.wrapping_add(17), 16);
    acc ^= m18::step_m18(acc.wrapping_add(18), 16);
    acc ^= m19::step_m19(acc.wrapping_add(19), 16);
    acc ^= m20::step_m20(acc.wrapping_add(20), 16);
    acc
}

fn main() {
    let res = run_all(2026);
    println!("multi_rust={}", res);
}
