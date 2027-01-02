//! dump FILE [OUT]: what is in it, and a sum of all samples to compare two wrappings of the same sound. OUT: the samples of all sounds in turns, 32-bit float.
use std::io::{Read, Write};

fn main() {
    let mut file = std::fs::File::open(std::env::args().nth(1).expect("a file")).unwrap();
    let mut d = decode::Decoder::default();
    let (mut block, mut n, mut rate, mut sum) = (vec![0u8; 65536], 0usize, 0u32, 0f64);
    let (mut loud, mut first, mut moved) = (vec![], vec![], vec![]);
    let mut out = std::env::args().nth(2).map(|o| std::io::BufWriter::new(std::fs::File::create(o).unwrap()));
    let began = std::time::Instant::now();
    loop {
        let got = file.read(&mut block).unwrap();
        if got == 0 { break }
        d.push(&block[..got], &mut |places, samples, r| {
            rate = r;
            if loud.len() != places.len() { loud = vec![0f64; places.len()]; moved = vec![0f32; places.len()]; first = places.to_vec() }
            for row in samples.chunks(places.len()) { for (l, s) in loud.iter_mut().zip(row) { *l += (s * s) as f64 } }
            for (i, p) in places.iter().enumerate() {
                if p.gain > 0.0 { moved[i] = moved[i].max((p.x - first[i].x).abs() + (p.y - first[i].y).abs() + (p.z - first[i].z).abs()) }
            }
            sum += samples.iter().map(|&s| s.abs() as f64).sum::<f64>();
            if let Some(out) = &mut out { for s in samples { out.write_all(&s.to_le_bytes()).unwrap() } }
            n += samples.len() / places.len();
        });
    }
    println!("{:?}, {} sounds, {:.3} s, errors {}, sum {:.6}, decoded in {:.2} s", d.found, loud.len(), n as f64 / rate.max(1) as f64, d.errors, sum, began.elapsed().as_secs_f64());
    for (i, l) in loud.iter().enumerate() { println!("  {i:2}: {:6.1} dB, moved {:.2}", 10.0 * (l / n as f64 + 1e-12).log10(), moved[i]) }
}
