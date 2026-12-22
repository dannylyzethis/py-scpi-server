# Virtual Oscilloscopes

Both types use the same acquisition engine, trigger controls, frozen records
and CH1–CH4 scenarios. Type B also accepts channel, timebase and waveform
commands. Choose a bench according to the commands your test program sends.

| Bench | Two inputs | Four inputs | Default transfer |
| --- | --- | --- | --- |
| [Type A](../examples/scope-a-bench.json) | `scope-a-2-channel` | `scope-a-4-channel` | `CURVE?` returns integer codes |
| [Type B](../examples/scope-b-bench.json) | `scope-b-2-channel` | `scope-b-4-channel` | `WAV:DATA?` returns volts |

## Type B quick start

From the repository root with this branch installed, run

```powershell
scpi-emulator --bench examples/scope-b-bench.json --start --web
```

Connect to `TCPIP::127.0.0.1::15558::SOCKET` with LF termination. Send one
line at a time and read each query reply before continuing.

```text
*RST
CHAN1:DISP ON
CHAN1:SCAL 1
TIM:SCAL 0.001
TRIG:EDGE:SOUR CHAN1
TRIG:EDGE:SLOP POS
TRIG:LEV 0
TRIG:SWE NORM
SING
*OPC?
MEAS:FREQ? CHAN1
MEAS:VPP? CHAN1
WAV:SOUR CHAN1
WAV:FORM ASC
WAV:POIN 8
WAV:PRE?
WAV:DATA?
SYST:ERR?
```

With the default generator, expect `1` for completion, about 1000 Hz and
2 V peak-to-peak, then a preamble and eight voltage samples. `WAV:POIN`
selects the first N samples. Measurements use the full record. Set
`ACQ:POIN` to change the generated record length before capture.
For continuous operation use `RUN` and `STOP`. Use `TFOR` to force a waiting
trigger. A single acquisition in normal mode waits for the requested edge,
so set a client timeout and use `TRIG:STATE?` before waiting on `*OPC?`
if the signal might never cross the level.

For binary transfers choose `WAV:FORM BYTE` or `WAV:FORM WORD` and set
`WAV:BYT LSBF` or `WAV:BYT MSBF` for little or big endian words. Read a
definite-length block of signed 8-bit or 16-bit codes and consume the final LF.
`WAV:PRE?` returns ten comma-separated numbers in this order

```text
format,type,points,count,xIncrement,xOrigin,xReference,yIncrement,yOrigin,yReference
```

Format is 0 for BYTE, 1 for WORD and 4 for ASCII. Type is 0 and count is 1.
Calculate volts as `(code - yReference) * yIncrement + yOrigin` and seconds
as `(index - xReference) * xIncrement + xOrigin` with a zero-based index.
`TIM:POS` sets the origin in seconds. `MEAS:AMPL?` returns half the peak-to-peak
span. `ACQ:MODE` and input impedance (`CHAN1:IMP 50` or `CHAN1:IMP 1E6`)
are stored settings only. No averaging, impedance loading, or peak detection
is applied. Only physical channel names are available as waveform sources.

## Type A quick start

Install the current branch and run the example from the repository root.

```powershell
scpi-emulator --bench examples/scope-a-bench.json --start --web
```

Connect to `TCPIP::127.0.0.1::15557::SOCKET` with LF termination. The
[example bench](../examples/scope-a-bench.json) uses driver `virtual-scope` and
model `scope-a-4-channel`. Choose `scope-a-2-channel` for two inputs. The optional
`bandwidth_hz` field defaults to 100000000 and reports metadata only.

## Capture and measure

Send each line separately and read each query response. The default signal on
each input is a 1 kHz sine, 1 V peak. The default record spans ten divisions
at 1 ms/division and has 2500 samples.

```text
*RST
CH1:SCALE 1
CH1:COUPLING DC
HOR:SCALE 0.001
HOR:RECORDLENGTH 2500
ACQ:STOPAFTER SEQUENCE
TRIG:SOUR BUS
*ESE 1
*SRE 32
ACQ:STATE RUN
*OPC
*TRG
*STB?
*ESR?
MEAS:FREQ? CH1
MEAS:RMS? CH1
```

Poll `*STB?` until bit 5 is set, with a timeout. Read `*ESR?` once and check
bit 0. Expect about 1000 Hz and 0.7071 V RMS. For immediate measurements set
`MEASU:IMM:SOURCE CH1`, then `MEASU:IMM:TYPE PK2PK` and query `MEASU:IMM:VALUE?`.
Other types include MEAN, RMS, MAXIMUM, MINIMUM, FREQUENCY and PERIOD.

Use `TRIG:SOUR INT` for automatic acquisition. With `TRIG:A:MODE NORMAL`,
the scope checks the live input on every arm using `TRIG:A:EDGE:SOURCE CH1`,
`TRIG:A:EDGE:SLOPE RISE` or `FALL`, and `TRIG:A:LEVEL 0`. If no crossing is
found, `TRIG:STATE?` reports READY. The scope rechecks about every 50 ms without
advancing the stream. Change the level, step the scenario, use `TRIG:FORCE` or
send `ACQ:STATE STOP`. For continuous acquisition use `ACQ:STOPAFTER RUNSTOP`
before RUN. STOP keeps the last completed record.

## Read a waveform

Before connecting the socket, load [the CH1 scenario](../examples/scenarios/scope-ch1.json)
on the dashboard and start it. The file supplies two eight-point traces in volts.
Unspecified channels retain their generated signal.

```text
DATA:SOURCE CH1
DATA:START 1
DATA:STOP 8
DATA:WIDTH 1
DATA:ENCDG ASCII
WFMOUTPRE:NR_PT?
WFMOUTPRE:XINCR?
WFMOUTPRE:YMULT?
CURVE?
```

Run this example before arming the scope. The first curve returns
`0,25,0,-25,0,25,0,-25`. Multiply each code by 0.04 V.
The next trace has half the amplitude, rounded to integer codes. Use width 2 for
higher resolution. The transfer window is one-based and inclusive. Query the
preamble before each transfer. It does not advance the scenario.

For signed binary samples choose `DATA:ENCDG RIBINARY` (big endian) or
`SRIBINARY` (little endian). Read the IEEE definite-length block by byte count,
then consume the trailing LF. Width is 1 or 2 bytes. Sample time is XZERO plus
the zero-based index times XINCR. YZERO and YOFF are zero.

## Repeat measurements on one capture

With the example scenario running, send the following commands.

```text
*RST
ACQ:STATE RUN
*OPC?
CURVE?
MEAS:RMS? CH1
CURVE?
ACQ:STATE RUN
*OPC?
MEAS:RMS? CH1
```

Both curves are identical. The first RMS is about 0.7071 V and the second
is about 0.3536 V. Each trigger samples every input once. Completion publishes
the samples, timebase and vertical scales together. Changes to these settings
take effect on the next capture. Transfer width, encoding and window still
apply immediately. Stop continuous acquisition before reading a preamble and
curve together to prevent a new capture between queries.

`*CLS` preserves the record. `*RST` or attaching another scenario clears it.
Before the first RUN, each curve or measurement reads the live input and
advances a read-driven stream. While waiting for the first capture, waveform
queries report error -230.

## Experimental limits

Trace length comes from the scenario or the configured generator length
(2–100000 samples). Measurements use the full voltage record before quantization.
Trigger and operation advancement use the shared acquisition engine. Edge
detection checks adjacent samples within one record. Analog filters and probes
are outside this model. Channel position and selection
are stored display settings. This driver is separate from the legacy CSV examples.
