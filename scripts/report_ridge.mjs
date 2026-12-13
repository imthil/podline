const KM_PER_DEGREE = 111.32;
const PENALTY = 10;

function frame(outlook) {
  const lat = outlook.start[0];
  const lonScale = KM_PER_DEGREE * Math.cos(lat * Math.PI / 180);
  const east = (outlook.end[1] - outlook.start[1]) * lonScale;
  const north = (outlook.end[0] - outlook.start[0]) * KM_PER_DEGREE;
  const length = Math.hypot(east, north);
  return {east: east / length, north: north / length, lonScale};
}

function displacement(outlook, target) {
  const axis = frame(outlook);
  const east = (target.longitude - outlook.start[1]) * axis.lonScale;
  const north = (target.latitude - outlook.start[0]) * KM_PER_DEGREE;
  const factor = 1800000 / (target.time - outlook.time);
  return [(east * axis.east + north * axis.north) * factor,
    (east * axis.north - north * axis.east) * factor];
}

function solve(matrix, rhs) {
  const rows = matrix.map((row, i) => [...row, rhs[i]]);
  const size = rhs.length;
  for (let i = 0; i < size; i++) {
    const pivot = rows[i][i];
    rows[i] = rows[i].map(value => value / pivot);
    for (let j = 0; j < size; j++) {
      if (j === i) continue;
      const factor = rows[j][i];
      rows[j] = rows[j].map((value, k) => value - factor * rows[i][k]);
    }
  }
  return rows.map(row => row[size]);
}

export function fitRidge(examples) {
  const size = examples[0].outlook.pattern.length;
  const mean = values => values.reduce((a, b) => a + b, 0) / values.length;
  const columns = Array.from({length: size}, (_, i) => examples.map(row => row.outlook.pattern[i]));
  const centers = columns.map(mean);
  const scales = columns.map((column, i) => Math.sqrt(mean(column.map(value => (value - centers[i]) ** 2))) || 1);
  const z = columns.map((column, i) => column.map(value => (value - centers[i]) / scales[i]));
  const dot = (a, b) => a.reduce((sum, value, j) => sum + value * b[j], 0);
  const covariance = z.map((a, i) => z.map((b, j) => dot(a, b) + (i === j ? PENALTY : 0)));
  const labels = examples.map(({outlook, target}) => displacement(outlook, target));
  const fits = [0, 1].map(index => {
    const column = labels.map(row => row[index]);
    const intercept = mean(column);
    const centered = column.map(value => value - intercept);
    return {intercept, coefficients: solve(covariance, z.map(feature => dot(feature, centered)))};
  });
  return {centers, scales, fits};
}

export function ridgeEndpoint(outlook, model) {
  const inputs = outlook.pattern.map((value, i) => (value - model.centers[i]) / model.scales[i]);
  let [along, cross] = model.fits.map(({intercept, coefficients}) =>
    inputs.reduce((sum, value, i) => sum + value * coefficients[i], intercept));
  const scale = Math.min(1, 5 / Math.hypot(along, cross));
  along *= scale;
  cross *= scale;
  const axis = frame(outlook);
  const east = along * axis.east + cross * axis.north;
  const north = along * axis.north - cross * axis.east;
  return [outlook.start[0] + north / KM_PER_DEGREE, outlook.start[1] + east / axis.lonScale];
}
