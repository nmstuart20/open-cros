use cros_kit::{CEILING_PA, FEATURES, GAINS, Kit, LOUDEST_PA, Limiter, Output, Unit};

const LOUD: [[i16; 5]; 16] = [[i16::MAX; 5]; 16];

/// The converter's number for the loudest sound allowed.
fn ceiling() -> i32 {
    (CEILING_PA / LOUDEST_PA * 8_388_608.0).ceil() as i32
}

fn play(output: &mut Output, y: f32) -> [i32; 16] {
    let mut played = [[0; 2]; 16];
    output.play(&[y; 16], &mut played);
    played.map(|[left, right]| {
        assert_eq!(left, right);
        left
    })
}

#[test]
fn it_is_silent_until_the_button_is_pressed() {
    let mut output = Output::new();
    for _ in 0..100 {
        assert_eq!(play(&mut output, 1.0), [0; 16]);
    }
    output.press();
    assert!(play(&mut output, 0.01).iter().any(|&y| y > 0));
    output.press();
    assert_eq!(play(&mut output, 0.01), [0; 16]);
}

#[test]
fn a_fault_silences_it_until_the_next_press() {
    let mut output = Output::new();
    // A fault while silent must not turn it on.
    output.fault();
    assert_eq!(play(&mut output, 1.0), [0; 16]);
    output.press();
    play(&mut output, 0.01);
    output.fault();
    for _ in 0..1000 {
        assert_eq!(play(&mut output, 0.01), [0; 16]);
    }
    output.press();
    assert!(output.is_on());
    assert!(play(&mut output, 0.01).iter().any(|&y| y > 0));
}

#[test]
fn nothing_gets_past_the_ceiling() {
    let mut output = Output::new();
    output.press();
    let mut loudest = 0;
    for block in 0..2000 {
        // Far beyond what an algorithm may give, with sudden steps.
        let y = [0.001, 1.0, -30.0, 0.0, 1e30, f32::NAN][block / 7 % 6];
        for y in play(&mut output, y) {
            loudest = loudest.max(y.abs());
        }
    }
    assert!(loudest <= ceiling(), "{loudest} > {}", ceiling());
    assert!(loudest >= ceiling() - 2, "never got loud: {loudest}");
}

#[test]
fn it_limits_like_the_simulator() {
    let (mut ours, mut simulated) = (Limiter::new(), crosim::device::Limiter::new());
    for n in 0..32_000 {
        let size = if n / 4000 % 2 == 0 { 2.0 } else { 0.3 };
        let x = (n as f32 * 0.37).sin() * size;
        let (a, b) = (ours.process(x), simulated.process(x));
        assert!((a - b).abs() < 1e-5, "{a} and {b} at {n}");
    }
}

#[test]
fn it_turns_on_gently() {
    let mut output = Output::new();
    output.press();
    let first = play(&mut output, 0.01)[0];
    let last = (0..60).map(|_| play(&mut output, 0.01)[15]).last().unwrap();
    assert!(first * 100 < last, "{first} and {last}");
}

struct Broken;

impl Unit for Broken {
    fn start(&mut self, _: &[f32; FEATURES]) -> bool {
        true
    }

    fn finish(&mut self, _: &mut [f32; GAINS]) -> bool {
        false
    }
}

#[test]
fn a_failing_neural_unit_silences_only_what_needs_it() {
    let mut kit = Box::new(Kit::new());
    kit.prepare();
    kit.press();
    let mut played = [[0; 2]; 16];
    let worked = (0..8).all(|_| kit.play(&LOUD, &mut played) && kit.think(&mut Broken));
    assert_eq!(worked, !cfg!(feature = "b8"));
    assert_eq!(kit.is_on(), worked);
}

#[test]
fn levels_are_in_db_spl() {
    let mut kit = Box::new(Kit::new());
    kit.prepare();
    let mut played = [[0; 2]; 16];
    // A square wave at the peak of a 114 dB sine is 3 dB louder.
    let half = i16::MAX / 2;
    kit.play(&[[half, -half, half / 10, 0, half]; 16], &mut played);
    let levels = kit.levels();
    assert!((levels[0] - 117.0).abs() < 0.1, "{levels:?}");
    assert!((levels[1] - levels[0]).abs() < 1e-3);
    assert!((levels[0] - levels[2] - 20.0).abs() < 0.1);
    assert!(levels[3] < 0.0);
}
