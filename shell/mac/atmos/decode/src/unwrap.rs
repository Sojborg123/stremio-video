//! Takes TrueHD and E-AC-3 out of IEC 61937, the wrapping that makes undecoded sound look like 16-bit samples. Raw streams pass as they are, in whole pieces.

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Kind {
    TrueHd,
    Eac3,
}

#[derive(Default)]
pub struct Unwrap {
    held: Vec<u8>,
    mat: Vec<u8>, // what came out of TrueHD's second wrapping and is not a whole access unit yet
    raw: Option<Kind>,
}

const WRAPPED: [u8; 4] = [0x72, 0xf8, 0x1f, 0x4e];
const MAT: usize = 61424;
/// (place, length) of the marks in a MAT frame: start, middle, end. The rest is TrueHD with zeros in between.
const MARKS: [(usize, usize); 3] = [(0, 20), (30708, 12), (61408, 16)];

impl Unwrap {
    pub fn push(&mut self, bytes: &[u8], out: &mut dyn FnMut(Kind, &[u8])) {
        self.held.extend_from_slice(bytes);
        let mut at = 0;
        while let Some(used) = self.next(at, out) {
            at += used;
        }
        self.held.drain(..at);
    }

    /// How many bytes are done with, or nothing when more are needed.
    fn next(&mut self, at: usize, out: &mut dyn FnMut(Kind, &[u8])) -> Option<usize> {
        let b = &self.held[at..];
        if b.len() < 8 { return None }
        if b[..4] == WRAPPED {
            self.raw = None;
            let size = u16::from_le_bytes([b[6], b[7]]) as usize;
            match b[4] & 0x7f {
                0x15 => {
                    let packet = b.get(8..8 + (size + 1) / 2 * 2)?;
                    let swapped: Vec<u8> = packet.chunks(2).flat_map(|w| [w[1], w[0]]).collect();
                    out(Kind::Eac3, &swapped[..size]);
                    return Some(8 + packet.len());
                }
                0x16 => {
                    let frame = b.get(8..8 + MAT)?;
                    let swapped: Vec<u8> = frame.chunks(2).flat_map(|w| [w[1], w[0]]).collect();
                    for (i, (place, length)) in MARKS.iter().enumerate() {
                        let end = MARKS.get(i + 1).map_or(MAT, |m| m.0);
                        self.mat.extend_from_slice(&swapped[place + length..end]);
                    }
                    units(&mut self.mat, out);
                    return Some(8 + MAT);
                }
                _ => return Some(4),
            }
        }
        if self.raw.is_none() {
            self.raw = if b[..2] == [0x0b, 0x77] { Some(Kind::Eac3) } else if b[4..7] == [0xf8, 0x72, 0x6f] { Some(Kind::TrueHd) } else { None };
        }
        match self.raw {
            Some(Kind::TrueHd) => {
                let n = b.len();
                out(Kind::TrueHd, b);
                Some(n)
            }
            Some(Kind::Eac3) => {
                let size = program(b)?;
                out(Kind::Eac3, &b[..size]);
                Some(size)
            }
            // silence between the packets, or the middle of one after a jump
            None => Some(1 + b[1..b.len() - 7].iter().position(|&x| x == WRAPPED[0] || x == 0x0b).unwrap_or(b.len() - 8)),
        }
    }
}

/// Whole access units from the front of `mat`. Each begins with its own length, zeros in between are filling.
fn units(mat: &mut Vec<u8>, out: &mut dyn FnMut(Kind, &[u8])) {
    let mut at = 0;
    while at + 2 <= mat.len() {
        let size = (u16::from_be_bytes([mat[at], mat[at + 1]]) & 0xfff) as usize * 2;
        if size == 0 {
            at += 2;
        } else if at + size <= mat.len() {
            out(Kind::TrueHd, &mat[at..at + size]);
            at += size;
        } else {
            break;
        }
    }
    mat.drain(..at);
}

const AC3: [usize; 19] = [32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640];

/// The length of one piece of raw E-AC-3: six blocks of the main part with what depends on it. Ends where the next main part begins, so that has to be there.
fn program(b: &[u8]) -> Option<usize> {
    let (mut at, mut blocks) = (0, 0);
    loop {
        let h = b.get(at..at + 6)?;
        if h[..2] != [0x0b, 0x77] { return Some(at.max(1)) }
        if h[5] >> 3 <= 10 {
            // On Blu-rays the main part is plain AC-3, always six blocks.
            if blocks >= 6 { return Some(at) }
            blocks = 6;
            at += AC3.get((h[4] & 63) as usize / 2).map_or(1, |rate| rate * 4); // at 48 kHz
            continue;
        }
        let (kind, sub) = (h[2] >> 6, h[2] >> 3 & 7);
        if kind != 1 && sub == 0 {
            if blocks >= 6 { return Some(at) }
            blocks += if h[4] >> 6 == 3 { 6 } else { [1, 2, 3, 6][(h[4] >> 4 & 3) as usize] };
        }
        at += ((h[2] as usize & 7) << 8 | h[3] as usize) * 2 + 2;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(all: &[u8], step: usize) -> Vec<(Kind, Vec<u8>)> {
        let (mut u, mut got) = (Unwrap::default(), vec![]);
        for part in all.chunks(step) { u.push(part, &mut |k, p| got.push((k, p.to_vec()))) }
        got
    }

    fn wrap(kind: u8, size: usize, body: &[u8], whole: usize) -> Vec<u8> {
        let mut w = WRAPPED.to_vec();
        w.extend([kind, 0]);
        w.extend((size as u16).to_le_bytes());
        w.extend(body.chunks(2).flat_map(|p| [*p.get(1).unwrap_or(&0), p[0]]));
        w.resize(whole, 0);
        w
    }

    #[test]
    fn eac3_in_any_portions() {
        let a: Vec<u8> = (0..1001).map(|i| (i % 251) as u8).collect();
        let b: Vec<u8> = (0..800).map(|i| (i % 13) as u8).collect();
        let all = [vec![0; 37 * 4], wrap(0x15, a.len(), &a, 24576), wrap(0x15, b.len(), &b, 24576)].concat();
        for step in [7, 4096, all.len()] { assert_eq!(run(&all, step), [(Kind::Eac3, a.clone()), (Kind::Eac3, b.clone())], "{step}"); }
    }

    #[test]
    fn truehd_across_the_marks() {
        // units of 1000 bytes: some lie across the middle mark and the end of the frame
        let unit = |n: u8| { let mut u = vec![n; 1000]; u[0] = 0xf1; u[1] = 0xf4; u };
        let mut inner = vec![];
        for n in 0..90 { inner.extend(unit(n)); inner.extend([0; 6]) }
        let room = MAT - 48;
        let mut all = vec![];
        for part in inner.chunks(room) {
            let mut part = part.to_vec();
            part.resize(room, 0);
            let first = MARKS[1].0 - 20;
            let second = MARKS[2].0 - MARKS[1].0 - 12;
            let frame = [vec![7; 20], part[..first].to_vec(), vec![7; 12], part[first..first + second].to_vec(), vec![7; 16]].concat();
            all.extend(wrap(0x16, MAT, &frame, 61440));
        }
        let got = run(&all, 5000);
        assert_eq!(got.len(), 90);
        for (n, g) in got.iter().enumerate() { assert_eq!(g, &(Kind::TrueHd, unit(n as u8))) }
    }
}
