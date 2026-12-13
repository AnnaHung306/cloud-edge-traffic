// SUMO and the control API use SI internally; the interface presents road speeds in km/hr.
export const SPEED_UNIT = 'km/hr';
const number = new Intl.NumberFormat('zh-TW', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function speedKmHr(speedMps) {
  if (typeof speedMps !== 'number' || !Number.isFinite(speedMps)) {
    throw new TypeError('A finite native speed is required');
  }
  return speedMps * 3.6;
}

export function formatSpeed(speedMps) {
  return `${number.format(speedKmHr(speedMps))} ${SPEED_UNIT}`;
}
