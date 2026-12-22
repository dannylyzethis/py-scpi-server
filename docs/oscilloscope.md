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
span. Input impedance (`CHAN1:IMP 50` or `CHAN1:IMP 1E6`) is stored without
simulating loading. Only physical channel names are available as waveform sources.

## Connect a signal generator

Run [the connected bench](../examples/connected-scope.json) instead of the
standalone Type B example. They use the same scope port.

```powershell
scpi-emulator --bench examples/connected-scope.json --start --web
```

The scope configuration `"ch1_source": "gen"` connects CH1 to instrument
`gen`, a `virtual-generator` with model `generator-1-output`. Use `ch2_source`
through `ch4_source` for other available channels. Each name must refer to a
generator on this bench. A loaded CH1 scenario takes precedence over that link.
Unlinked inputs without a scenario use the default sine.

On the **generator** at `TCPIP::127.0.0.1::15559::SOCKET`, send

```text
*RST
FUNC SQU
FREQ 1000
VOLT 4
VOLT:OFFS 0
FUNC:SQU:DCYC 25
OUTP ON
*OPC?
```

After reading `1`, use the **scope** at `TCPIP::127.0.0.1::15558::SOCKET`.

```text
*RST
ACQ:POIN 4000
SING
*OPC?
MEAS:FREQ? CHAN1
MEAS:VPP? CHAN1
MEAS:DUTY? CHAN1
MEAS:PWID? CHAN1
```

Expect about 1000 Hz, 4 V peak-to-peak, 25% duty and 0.00025 seconds.
Change the generator and capture again to see the new signal. A frozen record
stays unchanged until the next completed capture.

The output starts off. `FUNC` accepts SIN, SQU, PULS, RAMP, TRI and DC.
`VOLT` sets peak-to-peak volts, `VOLT:OFFS` sets the DC level and `PHAS`
sets degrees. For sinusoidal modulation use `AM:INT:FREQ 100`, `AM:DEPT 50`
and `AM:STAT ON` for 50% AM, or `FM:INT:FREQ 100`, `FM:DEV 20` and
`FM:STAT ON` for 20 Hz deviation.

For a triggered burst, enable output, then send `BURS:NCYC 3`, `BURS:STAT ON`,
`TRIG:SOUR BUS` and `INIT` to the generator. It holds the offset until
`*TRG`. Send `*TRG` before `*OPC?` and then capture on the scope.
Each capture replays those three cycles starting at time zero until rearmed.
The generator samples a deterministic time grid without wall-clock drift,
cable loss or filtering. Choose sufficient record depth to avoid aliasing.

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

## Acquisition modes and statistics

Both scope types accept `ACQ:POIN` from 2 to 100000. The record spans ten
divisions. A shorter scenario limits the available points. Configure the mode
before RUN or SING.

| Command | Result |
| --- | --- |
| `ACQ:MODE SAMPLE` | Select evenly spaced samples up to the requested depth |
| `ACQ:MODE HIRES` | Average samples within each time bin |
| `ACQ:MODE PEAKDETECT` | Keep the minimum and maximum of each bin in time order, rounding odd depths down to an even count |
| `ACQ:MODE AVERAGE` | Average corresponding samples across `ACQ:NUMAV 4` triggers by default, adjustable from 1 to 1024 |

HIRES and PEAKDETECT sample generated inputs at four times the requested
depth. Scenario processing uses only the supplied points. Averaging requires
matching time axes. Each bus-triggered average needs one `*TRG` per input
record. Wait for completion after the last trigger. Read-driven streams advance
per trigger, operation-driven streams once per finished average.

Use `MEAS:RISE?` and `MEAS:FALL?` for interpolated 10–90% transition times,
`MEAS:PWID?` and `MEAS:NWID?` for positive and negative widths in seconds,
`MEAS:DUTY?` for percent high and `MEAS:OVER?` for positive overshoot percent.
These pulse estimates use median low and high levels on either side of midrange.
Missing transitions report -230.

Set `MEAS:IMM:SOUR CH1`, `MEAS:IMM:TYP PK2PK` and `MEAS:STAT:STATE ON`.
Each completed capture adds one valid observation to the selected channel and
measurement. `MEAS:STAT?` returns count, minimum, maximum, mean and population
standard deviation. Repeated queries do not add observations. Use
`MEAS:STAT:RES` to clear all accumulated statistics.

## Experimental limits

Trace length comes from the scenario or the configured generator length
(2–100000 samples). Measurements use the full voltage record before quantization.
Trigger and operation advancement use the shared acquisition engine. Edge
detection checks adjacent samples within one record. Analog filters and probes
are outside this model. Channel position and selection
are stored display settings. This driver is separate from the legacy CSV examples.
