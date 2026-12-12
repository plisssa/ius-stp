/* Сверка модели в браузере с Python: node evaluation/web/check_model.js — расчёт и 10 000 прогонов Монте-Карло совпадают с teo/results.json до рубля. */
const path = require('path');
const T = require(path.join(__dirname, 'teo-model.js'));
const inp = require(path.join(__dirname, 'teo_input.json'));
const R = require(path.join(__dirname, '..', 'teo', 'results.json'));
const a = inp.assumptions, tasks = inp.tasks;
let bad = 0;
const eq = (name, js, py) => { if (js !== py) { bad++; console.log('расхождение', name, js, py); } };
eq('dev S1', T.development(a, tasks, false).cost, R.development.S1.cost);
eq('dev S2S3', T.development(a, tasks, true).cost, R.development.S2_S3.cost);
eq('dev hours', T.development(a, tasks, true).hours, R.development.S2_S3.hours);
for (const s of ['S1', 'S2', 'S3']) {
  eq('impl ' + s, T.implementation(a, s), R.implementation[s]);
  const c = T.cashflow(a, tasks, s);
  eq('npv ' + s, c.npv, R.cashflow[s].npv); eq('dpp ' + s, c.dpp_years, R.cashflow[s].dpp_years); eq('tco ' + s, c.tco, R.cashflow[s].tco);
  eq('flows ' + s, JSON.stringify(c.flows), JSON.stringify(R.cashflow[s].flows));
}
for (const s of ['S2', 'S3']) eq('ai ' + s, T.cashflow(a, tasks, s, 'S1').npv, R.ai_increment[s].npv);
eq('s1 need', T.s1RequiredBenefit(a, tasks), R.s1_required_benefit);
const t0 = Date.now();
T.monteCarlo(a, tasks, { runs: 10000, seed: 2026, chunk: 100000 }).then(({ npv }) => {

  for (const [p, xs] of Object.entries(npv)) {
    const s = T.summary(xs), r = R.monte_carlo.pairs[p];
    for (const k of ['p5', 'p50', 'p95', 'mean', 'p_positive']) eq(`mc ${p} ${k}`, s[k], r[k]);
  }
  console.log(bad ? `Расхождений: ${bad}` : 'Модель в браузере совпадает с Python: денежные потоки, NPV, TCO, порог S1 и 10 000 прогонов Монте-Карло');
});
