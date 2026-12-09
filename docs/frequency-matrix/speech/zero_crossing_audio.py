"""Audio through a comparator (zero-crossing rate), as the chip front end would see it.

Pure tone, tone + harmonic, chord, tone + noise; with and without hysteresis.
    python zero_crossing_audio.py
"""
import math, random
FS = 2_000_000          # simulation sample rate
T = 0.2                 # seconds
def zc_rate(sig, hyst=0.0):
    """Rising edges of a comparator with hysteresis +-hyst -> Hz."""
    state, rises = 0, 0
    n = int(FS*T)
    for i in range(n):
        x = sig(i/FS)
        if state == 0 and x > hyst: state, rises = 1, rises+1
        elif state == 1 and x < -hyst: state = 0
    return rises / T
random.seed(1)
cases = {
 "pure 440 Hz tone": lambda t: math.sin(2*math.pi*440*t),
 "440 Hz + 3rd harmonic at 0.2": lambda t: math.sin(2*math.pi*440*t)+0.2*math.sin(2*math.pi*1320*t),
 "440 Hz + 3rd harmonic at 0.6": lambda t: math.sin(2*math.pi*440*t)+0.6*math.sin(2*math.pi*1320*t),
 "two notes 440 + 554 Hz (chord)": lambda t: math.sin(2*math.pi*440*t)+math.sin(2*math.pi*554.37*t),
 "440 Hz + noise (SNR ~20 dB)": lambda t: math.sin(2*math.pi*440*t)+random.gauss(0,0.07),
}
for name, s in cases.items():
    print(f"{name:34s} no hysteresis {zc_rate(s):8.1f} Hz   hysteresis 0.2 {zc_rate(s,0.2):8.1f} Hz")
