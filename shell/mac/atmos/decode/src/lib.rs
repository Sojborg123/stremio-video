//! Atmos in TrueHD and E-AC-3, raw or in the IEC 61937 wrapping that a player sends to a receiver, becomes up to 16 sounds and the place of each.
//! Places are in the room's cube: x from left -1 to right 1, y from behind -1 to the front 1, z from the ears 0 to the ceiling 1.

mod unwrap;

use std::ffi::c_void;

use openjoc_api::{DialnormMode, DrcPolicy, OpenJocConfig, OpenJocPacket, OpenJocSession};
use truehd::process::decode::DecodedAccessUnit;
use truehd::process::stream::{StreamDecoder, StreamDecoderConfig};
use truehd::structs::channel::ChannelLabel;
use truehd::structs::oamd::{GAIN_MINUS_INFINITY, ObjectAudioMetadataPayload, SpeakerLabels};
pub use unwrap::{Kind, Unwrap};

pub const MOST: usize = 16;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Place {
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub gain: f32,
    pub bass: bool, // has no place
}

const fn at(x: f32, y: f32, z: f32) -> Place {
    Place { x, y, z, gain: 1.0, bass: false }
}

const BASS: Place = Place { bass: true, ..at(0.0, 0.0, 0.0) };
const WIDE: f32 = 42.0 / 62.0;

/// OpenJOC puts the sounds of E-AC-3 into the 15 loudspeakers and the bass of 9.1.6 itself.
const DOME: [Place; 16] = [
    at(-1.0, 1.0, 0.0), at(1.0, 1.0, 0.0), at(0.0, 1.0, 0.0), BASS, at(-1.0, -1.0, 0.0), at(1.0, -1.0, 0.0), at(-1.0, 0.0, 0.0), at(1.0, 0.0, 0.0),
    at(-1.0, WIDE, 0.0), at(1.0, WIDE, 0.0), at(-1.0, 1.0, 1.0), at(1.0, 1.0, 1.0), at(-1.0, 0.0, 1.0), at(1.0, 0.0, 1.0), at(-1.0, -1.0, 1.0), at(1.0, -1.0, 1.0),
];

fn speaker(label: ChannelLabel) -> Place {
    use ChannelLabel::*;
    match label {
        L => at(-1.0, 1.0, 0.0),
        R => at(1.0, 1.0, 0.0),
        C => at(0.0, 1.0, 0.0),
        LFE | LFE2 => BASS,
        Ls => at(-1.0, 0.0, 0.0),
        Rs => at(1.0, 0.0, 0.0),
        Lb => at(-1.0, -1.0, 0.0),
        Rb => at(1.0, -1.0, 0.0),
        Cb => at(0.0, -1.0, 0.0),
        Lsc => at(-0.5, 1.0, 0.0),
        Rsc => at(0.5, 1.0, 0.0),
        Lsd => at(-1.0, 0.5, 0.0),
        Rsd => at(1.0, 0.5, 0.0),
        Lw => at(-1.0, WIDE, 0.0),
        Rw => at(1.0, WIDE, 0.0),
        Tfl => at(-1.0, 1.0, 1.0),
        Tfc => at(0.0, 1.0, 1.0),
        Tfr => at(1.0, 1.0, 1.0),
        Tsl => at(-1.0, 0.0, 1.0),
        Tc => at(0.0, 0.0, 1.0),
        Tsr => at(1.0, 0.0, 1.0),
        Tbl => at(-1.0, -1.0, 1.0),
        Tbr => at(1.0, -1.0, 1.0),
    }
}

/// Sounds on their way from one place to another.
#[derive(Default)]
struct Moves {
    now: Vec<Place>,
    goal: Vec<Place>,
    left: f32, // samples until they are there
    objects: bool,
}

impl Moves {
    // shortcut: of several updates in one piece of 40 samples only the last counts, if a film is found where that can be heard
    fn take(&mut self, meta: &ObjectAudioMetadataPayload) {
        let Some(element) = &meta.object_element else { return };
        let beds: Vec<_> = meta.program_assignment.bed_assignment.iter().flat_map(|b| b.to_index_vec()).collect();
        let places = meta.get_damf_pos();
        let count = self.now.len();
        for (i, goal) in self.goal.iter_mut().enumerate().take(count) {
            let Some(block) = element.object_data.get(i).and_then(|b| b.last()) else { continue };
            if block.b_object_in_bed_or_isf {
                if let Some(label) = beds.get(i).and_then(|&b| SpeakerLabels::from_u8(b as u8)) {
                    let p = label.pos();
                    *goal = if matches!(label, SpeakerLabels::LFE | SpeakerLabels::LFE2) { BASS } else { at(p[0], p[1], p[2]) };
                }
            } else if let (false, Some(p)) = (block.b_object_not_active, places.get(i).and_then(|b| b.last())) {
                *goal = at(p[0] as f32, p[1] as f32, p[2] as f32);
            }
            let gain = block.object_basic_info.object_gain;
            goal.gain = if block.b_object_not_active || gain == GAIN_MINUS_INFINITY { 0.0 } else { 10f32.powf(gain as f32 / 20.0) };
        }
        self.left = element.md_update_info.block_update_info.last().map_or(0.0, |b| b.ramp_duration as f32);
    }

    fn step(&mut self, samples: f32) {
        let part = if self.left > samples { samples / self.left } else { 1.0 };
        for (now, goal) in self.now.iter_mut().zip(&self.goal) {
            let go = |a: f32, b: f32| a + (b - a) * part;
            *now = Place { x: go(now.x, goal.x), y: go(now.y, goal.y), z: go(now.z, goal.z), gain: go(now.gain, goal.gain), bass: goal.bass };
        }
        self.left = (self.left - samples).max(0.0);
    }
}

/// What the sound turned out to be.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Found {
    #[default]
    Nothing = 0,
    TrueHd = 1,
    TrueHdAtmos = 2,
    Eac3Atmos = 3,
    Unusable = 4, // the player has to decode it
}

pub struct Decoder {
    unwrap: Unwrap,
    truehd: StreamDecoder,
    moves: Moves,
    joc: Option<OpenJocSession>,
    time: i64,          // samples of E-AC-3 that came in
    given: i64,         // and up to where they went out
    misses: u32,        // packets in a row without sound
    pub found: Found,
    pub errors: u32,
}

/// Receives the sounds' places, the samples of all sounds in turns, and the rate.
pub type Sink<'a> = &'a mut dyn FnMut(&[Place], &[f32], u32);

fn truehd() -> StreamDecoder {
    StreamDecoder::new(StreamDecoderConfig::default())
}

impl Default for Decoder {
    fn default() -> Self {
        Self { unwrap: Unwrap::default(), truehd: truehd(), moves: Moves::default(), joc: None, time: 0, given: 0, misses: 0, found: Found::Nothing, errors: 0 }
    }
}

impl Decoder {
    pub fn push(&mut self, bytes: &[u8], sink: Sink) {
        let mut unwrap = std::mem::take(&mut self.unwrap);
        unwrap.push(bytes, &mut |kind, packet| match kind {
            Kind::TrueHd => self.push_truehd(packet, sink),
            Kind::Eac3 => self.push_eac3(packet, sink),
        });
        self.unwrap = unwrap;
    }

    fn push_truehd(&mut self, packet: &[u8], sink: Sink) {
        let Self { truehd: stream, moves, found, .. } = self;
        let result = stream.push_bytes_with::<truehd::process::stream::StreamError>(packet, |frame| {
            if let Some(best) = frame.presentations.iter().last() {
                let unit = best.decoded;
                if !unit.is_duplicate {
                    *found = give(unit, frame.configuration_changed, moves, sink);
                }
            }
            Ok(())
        });
        if result.is_err() {
            self.errors += 1;
            self.truehd = truehd(); // goes on at the next place where a stream can begin, a few milliseconds later
        }
    }

    fn push_eac3(&mut self, packet: &[u8], sink: Sink) {
        if self.found == Found::Unusable { return }
        if self.joc.is_none() {
            let config = OpenJocConfig { speaker_layout: "9.1.6".into(), drc: DrcPolicy::Disabled, dialnorm: DialnormMode::Analog, ..Default::default() };
            self.joc = OpenJocSession::new(config).ok();
        }
        let Some(joc) = &mut self.joc else { return self.found = Found::Unusable };
        let result = joc.push_packet(OpenJocPacket { data: packet, pts_samples: Some(self.time), discontinuity: false, preroll: false });
        self.time += 1536; // always, a packet is six blocks of 256
        if result.is_err() {
            self.errors += 1;
            self.misses += 1;
            self.joc = None;
            if self.misses == 8 { self.found = Found::Unusable }
            return;
        }
        while let Some(frame) = joc.receive_frame() {
            (self.found, self.misses) = (Found::Eac3Atmos, 0);
            let start = frame.pts_samples.unwrap_or(self.time);
            // A packet that could not be read becomes silence, or all that follows would be too early for the picture.
            let gap = (start - self.given).clamp(0, 48000) as usize;
            if gap > 0 { sink(&DOME, &vec![0.0; gap * MOST], frame.sample_rate) }
            sink(&DOME, &frame.interleaved_f32, frame.sample_rate);
            self.given = start + frame.sample_count as i64;
        }
    }
}

fn give(unit: &DecodedAccessUnit, changed: bool, moves: &mut Moves, sink: Sink) -> Found {
    if changed || moves.now.len() != unit.channel_count {
        moves.now = unit.channel_labels.iter().map(|&l| speaker(l)).collect();
        // Objects are silent until it is said where they are.
        moves.now.resize(unit.channel_count, Place::default());
        moves.goal = moves.now.clone();
        moves.left = 0.0;
        moves.objects = false;
    }
    moves.objects |= !unit.oamd.is_empty();
    for meta in &unit.oamd { moves.take(meta) }
    moves.step(unit.sample_length as f32);
    let samples: Vec<f32> = unit.pcm_data[..unit.sample_length].iter().flat_map(|row| row[..unit.channel_count].iter().map(|&s| s as f32 / 8_388_608.0)).collect();
    sink(&moves.now, &samples, unit.sampling_frequency);
    if moves.objects { Found::TrueHdAtmos } else { Found::TrueHd }
}

// For Swift. One thread at a time.

#[unsafe(no_mangle)]
pub extern "C" fn atmos_new() -> *mut Decoder {
    Box::into_raw(Box::default())
}

/// # Safety
/// `d` is from `atmos_new` and not used after this.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn atmos_free(d: *mut Decoder) {
    drop(unsafe { Box::from_raw(d) });
}

type CSink = extern "C" fn(*mut c_void, *const Place, u32, *const f32, u32, u32);

/// # Safety
/// `d` is from `atmos_new`, `bytes` has `len` bytes. What `sink` gets is only valid during the call: who, places, how many, samples, how many of each, rate.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn atmos_push(d: *mut Decoder, bytes: *const u8, len: usize, sink: CSink, who: *mut c_void) -> Found {
    let (d, bytes) = unsafe { (&mut *d, std::slice::from_raw_parts(bytes, len)) };
    let ok = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        d.push(bytes, &mut |places, samples, rate| sink(who, places.as_ptr(), places.len() as u32, samples.as_ptr(), (samples.len() / places.len()) as u32, rate));
    }));
    if ok.is_err() {
        *d = Decoder { found: Found::Unusable, ..Default::default() };
    }
    d.found
}
