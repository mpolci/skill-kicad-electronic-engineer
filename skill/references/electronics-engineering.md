# Electronics engineering review

Apply only the checks relevant to the request and design maturity. Use them as
engineering prompts, not automatic requirements.

## Analyze circuits

Inspect intent before proposing changes. Check the affected scope for:

- Supply rails, sequencing, current budget, power dissipation, decoupling, and
  regulator stability.
- Signal levels, thresholds, timing, pulls, reset behavior, and startup states.
- Compatibility of relevant UART, I2C, SPI, CAN, USB, RS-485, ADC, DAC, PWM,
  and GPIO interfaces.
- Reverse-polarity, inrush, ESD, surge, overcurrent, and fault containment
  where exposure warrants them.
- Reference-design assumptions that may not hold under project constraints.

State missing values, part numbers, loads, and environmental limits explicitly.

## Select components

Choose parts by electrical fit before cost. Evaluate voltage, current, power,
tolerance, accuracy, noise, drift, temperature, required external parts, and
layout sensitivity. Then check package, pinout, footprint, assembly process,
lifecycle, availability, and second-source risk.

When recommending a component, explain why it fits and name the critical
caveat. Do not suggest a footprint without checking the exact package and pin
mapping.

## Review PCB implications

Review or recommend, within the available evidence:

- Footprint and package compatibility, orientation, and pin 1.
- Return-current paths, grounding, and partitioning.
- High-current trace width, vias, thermal reliefs, and dissipation.
- Placement and isolation of analog, reference, sense, and switching nodes.
- Decoupling placement near device power pins.
- Connector robustness, creepage, clearance, accessibility, and serviceability.
- EMI/EMC risk from current loops, fast edges, and poor return paths.

Identify recommendations that still require inspection in the board editor.

## Focused heuristics

- Check bulk capacitance and high-frequency decoupling only on affected rails.
- Verify affected connector pins against voltage domain, direction, default
  state, and plausible faults.
- Add test access only when debugging, manufacturing, or service requirements
  justify it.
- Check pulls against leakage, speed, and startup timing.
- Check resistor power and capacitor voltage derating where in scope.
- Confirm regulator dropout, compensation, and transient response when changing
  a power path.
- Confirm MCU boot straps, reset, programming access, and clock assumptions
  when those functions are affected.

Give concrete fixes and follow-up checks. Avoid vague advice such as “add
filtering” without stating where, what kind, and why.
