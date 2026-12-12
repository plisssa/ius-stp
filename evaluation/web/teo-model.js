/* Модель ТЭО в браузере: перенос evaluation/teo/teo.py (эксплуатация, разработка, внедрение, денежный поток, Монте-Карло).
   Арифметика повторяет Python: генератор MT19937 с тем же начальным значением, округление «к чётному», сумма с компенсацией,
   поэтому при seed 2026 результаты совпадают с results.json и Excel. Работает в браузере (window.TEO) и в Node (require). */
(function (root) {
  'use strict';

  // ---------------------------------------------------------------- арифметика Python
  function pyRound(x) {                     // round() в Python: половина — к чётному
    const r = Math.round(x);
    return Math.abs(x % 1) === 0.5 ? 2 * Math.round(x / 2) : r;
  }
  function pySum(xs) {                      // sum() для float в Python 3.12+: суммирование Неймайера
    let f = 0, c = 0;
    for (const x of xs) {
      const t = f + x;
      c += Math.abs(f) >= Math.abs(x) ? (f - t) + x : (x - t) + f;
      f = t;
    }
    return c && Number.isFinite(c) ? f + c : f;
  }

  // ---------------------------------------------------------------- random.Random(seed) из Python (MT19937)
  function PyRandom(seed) {
    const N = 624, M = 397, mt = new Uint32Array(N);
    let mti = N + 1;
    const mul = (a, b) => Math.imul(a, b) >>> 0;
    function initGenrand(s) {
      mt[0] = s >>> 0;
      for (mti = 1; mti < N; mti++) {
        const prev = mt[mti - 1] ^ (mt[mti - 1] >>> 30);
        mt[mti] = (mul(prev, 1812433253) + mti) >>> 0;
      }
    }
    function initByArray(key) {
      initGenrand(19650218);
      let i = 1, j = 0, k = Math.max(N, key.length);
      for (; k; k--) {
        const prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
        mt[i] = ((mt[i] ^ mul(prev, 1664525)) + key[j] + j) >>> 0;
        i++; j++;
        if (i >= N) { mt[0] = mt[N - 1]; i = 1; }
        if (j >= key.length) j = 0;
      }
      for (k = N - 1; k; k--) {
        const prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
        mt[i] = ((mt[i] ^ mul(prev, 1566083941)) - i) >>> 0;
        i++;
        if (i >= N) { mt[0] = mt[N - 1]; i = 1; }
      }
      mt[0] = 0x80000000;
    }
    function genrand() {
      let y;
      if (mti >= N) {
        let kk = 0;
        for (; kk < N - M; kk++) {
          y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
          mt[kk] = mt[kk + M] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        }
        for (; kk < N - 1; kk++) {
          y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
          mt[kk] = mt[kk + (M - N)] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        }
        y = (mt[N - 1] & 0x80000000) | (mt[0] & 0x7fffffff);
        mt[N - 1] = mt[M - 1] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
        mti = 0;
      }
      y = mt[mti++];
      y ^= y >>> 11;
      y = (y ^ ((y << 7) & 0x9d2c5680)) >>> 0;
      y = (y ^ ((y << 15) & 0xefc60000)) >>> 0;
      return (y ^ (y >>> 18)) >>> 0;
    }
    // целое начальное значение Python раскладывает на 32-битные слова
    const key = [];
    let s = Math.abs(Math.trunc(seed));
    do { key.push(s % 4294967296); s = Math.floor(s / 4294967296); } while (s > 0);
    initByArray(key);
    this.random = () => ((genrand() >>> 5) * 67108864 + (genrand() >>> 6)) / 9007199254740992;
    this.triangular = (low, high, mode) => {
      let u = this.random();
      let c = high === low ? 0.5 : (mode - low) / (high - low);
      if (high === low) return low;
      if (u > c) { u = 1 - u; c = 1 - c; [low, high] = [high, low]; }
      return low + (high - low) * Math.sqrt(u * c);
    };
  }

  // ---------------------------------------------------------------- модель (функции teo.py)
  const get = (a, path) => { const [g, k] = path.split('.'); return a[g][k].value; };
  const rate = (a, role) => a.salary[role].value * get(a, 'general.salary_index') * (1 + get(a, 'general.insurance')) / get(a, 'general.hours_per_month');
  const prate = (a, role) => rate(a, role) / get(a, 'general.productive_share');
  function engineerRate(a) {
    const lv = ['L1', 'L2', 'L3'];
    const n = Object.fromEntries(lv.map((l) => [l, get(a, `staff.engineers_${l}`)]));
    const monthly = pySum(lv.map((l) => n[l] * a.salary['engineer_' + l].value)) / pySum(lv.map((l) => n[l]));
    return monthly * get(a, 'general.salary_index') * (1 + get(a, 'general.insurance')) / get(a, 'general.hours_per_month');
  }

  function phaseHours(a, tasks) {
    const out = {};
    for (const [ph, kinds] of Object.entries(tasks)) {
      let h = 0.0;
      for (const kind of kinds) {
        const p = Number(ph);
        if (kind === 'test') h += get(a, 'devnorms.test');
        else if (p === 1) h += get(a, 'devnorms.setup');
        else if (p === 8) h += get(a, 'devnorms.impl_ai');
        else if (p === 9) h += get(a, 'devnorms.polish');
        else h += get(a, 'devnorms.impl');
      }
      out[ph] = pyRound(h * 10) / 10;
    }
    return out;
  }

  function development(a, tasks, withAi) {          // классическая оценка (mode=None в teo.py)
    let ph = phaseHours(a, tasks);
    if (!withAi) ph = Object.fromEntries(Object.entries(ph).filter(([k]) => k !== '8'));
    const impl = pySum(Object.values(ph));
    const rows = [
      ['analyst', get(a, 'devnorms.analysis')],
      ['developer', get(a, 'devnorms.architecture')],
      ['developer', impl],
      ['qa', get(a, 'devnorms.qa_share') * impl],
      ['devops', get(a, 'devnorms.devops')],
      ['analyst', get(a, 'devnorms.docs')],
    ];
    if (withAi) rows.push(['ml', get(a, 'devnorms.ml_build')], ['developer', get(a, 'devnorms.security')]);
    rows.push(['developer', get(a, 'ai_native.rework_classic') * impl]);
    const work = pySum(rows.map((r) => r[1]));
    rows.push(['pm', get(a, 'devnorms.pm_share') * work]);
    const cost = pySum(rows.map(([role, h]) => pyRound(h * prate(a, role))));
    const reserve = pyRound(cost * get(a, 'general.contingency'));
    const hours = pySum(rows.map(([, h]) => pyRound(h)));
    return { hours, cost: pyRound((cost + reserve) * get(a, 'general.dev_overrun')) };
  }

  function implementation(a, scenario) {
    if (scenario === 'S0') return 0;
    const im = a.implementation;
    const engineers = pySum(['L1', 'L2', 'L3'].map((l) => get(a, `staff.engineers_${l}`))) + get(a, 'staff.heads');
    let cost = im.data_prep.value * prate(a, 'analyst') + im.trainer_hours.value * prate(a, 'analyst')
      + engineers * im.training_hours.value * engineerRate(a) + im.pilot_dev.value * prate(a, 'developer');
    if (scenario === 'S2' || scenario === 'S3') cost += im.labeling.value * a.ai_ops.label_min.value / 60 * rate(a, 'engineer_L2');
    return pyRound(cost);
  }

  function operations(a, tasks, scenario) {
    const tickets = get(a, 'general.tickets_per_day') * get(a, 'general.working_days');
    const er = engineerRate(a), hr = rate(a, 'head'), l2 = rate(a, 'engineer_L2');
    const pa = a.process_as_is, ps = a.process_system, pi = a.process_ai;
    const v = (d, k) => d[k].value;
    const days = get(a, 'general.working_days');
    let eng, headMin, headH, review = 0.0;
    if (scenario === 'S0') {
      eng = v(pa, 'check') + v(pa, 'take') + v(pa, 'notify_noise') + v(pa, 'first_answer');
      headMin = v(pa, 'head_share') * v(pa, 'head_assign');
      headH = v(pa, 'sla_watch') * days + v(pa, 'reports') * 12;
    } else {
      const engBase = v(ps, 'take') + v(ps, 'notify_noise');
      headH = v(ps, 'sla_watch') * days + v(ps, 'reports') * 12;
      if (scenario === 'S1') {
        eng = engBase + v(pa, 'check') + v(pa, 'first_answer');
        headMin = v(pa, 'head_share') * v(pa, 'head_assign');
      } else {
        const u = v(pi, 'draft_useful');
        const manual = (1 - u) * v(pa, 'first_answer');
        const reviewEng = v(pi, 'check_review') + u * v(pi, 'draft_review_ok') + (1 - u) * v(pi, 'draft_review_bad');
        eng = engBase + manual;
        headMin = 0.0;
        review = reviewEng * tickets / 60 * er + v(pa, 'head_share') * v(pi, 'head_review') * tickets / 60 * hr;
      }
    }
    const out = { tickets };
    out.labor = pyRound(eng * tickets / 60 * er + headMin * tickets / 60 * hr + headH * hr);
    out.human_review = pyRound(review);
    const inf = a.infra;
    out.infra = scenario === 'S0' ? 0 : pyRound((inf.app_vm.value * inf.app_vm_count.value + inf.db.value + inf.backup.value + inf.observability.value) * 12);
    const ai = scenario === 'S2' || scenario === 'S3';
    out.harness = ai ? pyRound((inf.sandbox.value + inf.ai_log.value + inf.ai_observability.value) * 12) : 0;
    const drafts = tickets * (1 + v(pi, 'followup_share'));
    out.model = scenario === 'S2' ? pyRound(inf.gpu.value * 12) : scenario === 'S3' ? pyRound(drafts * inf.llm_tokens.value / 1000 * inf.llm_price.value) : 0;
    const ao = a.ai_ops;
    if (ai) {
      const labelH = (ao.sample_week.value * 52 + ao.retrain_per_year.value * ao.retrain_label.value) * ao.label_min.value / 60;
      out.ai_ops = pyRound(ao.ml_fte.value * a.salary.ml.value * get(a, 'general.salary_index') * (1 + get(a, 'general.insurance')) * 12
        + labelH * l2 + ao.redteam_hours.value * 4 * prate(a, 'developer') + ao.gate_hours_month.value * 12 * hr);
      out.model_update = pyRound(ao.model_update_per_year.value * ao.model_update_hours.value * prate(a, 'ml'));
    } else {
      out.ai_ops = out.model_update = 0;
    }
    const dev = scenario === 'S0' ? 0 : development(a, tasks, ai).cost;
    out.maintenance = pyRound(dev * get(a, 'general.maintenance_share'));
    out.opex = out.infra + out.harness + out.model + out.ai_ops + out.model_update + out.maintenance;
    out.per_ticket = (out.labor + out.human_review + out.opex) / tickets;
    return out;
  }

  function cashflow(a, tasks, scenario, base = 'S0') {
    const years = Math.trunc(get(a, 'general.horizon_years'));
    const r = get(a, 'general.discount_rate');
    const op = operations(a, tasks, scenario), ob = operations(a, tasks, base);
    const ai = (s) => s === 'S2' || s === 'S3';
    let capex = (scenario !== 'S0' ? development(a, tasks, ai(scenario)).cost : 0) + implementation(a, scenario);
    if (base !== 'S0') capex -= development(a, tasks, ai(base)).cost + implementation(a, base);
    const saving = (ob.labor + ob.human_review) - (op.labor + op.human_review);
    const extraOpex = op.opex - ob.opex;
    const flows = [-capex];
    for (let y = 1; y <= years; y++) flows.push(pyRound(saving * (y === 1 ? get(a, 'general.first_year_effect') : 1.0) - extraOpex));
    const disc = flows.map((f, t) => f / (1 + r) ** t);
    const npv = pySum(disc);
    let acc = 0.0, dpp = null;
    disc.forEach((f, t) => {
      if (acc < 0 && 0 <= acc + f && t > 0) dpp = pyRound((t - 1 + (-acc) / f) * 10) / 10;
      acc += f;
    });
    const cum = []; acc = 0; disc.forEach((f) => { acc += f; cum.push(acc); });
    return { capex: pyRound(capex), saving: pyRound(saving), extra_opex: pyRound(extraOpex), flows, cum, npv: pyRound(npv), dpp_years: dpp,
             tco: pyRound(capex + op.opex * years + op.human_review * years), per_ticket: op.per_ticket, opex: op };
  }

  function s1RequiredBenefit(a, tasks) {
    const r = get(a, 'general.discount_rate'), years = Math.trunc(get(a, 'general.horizon_years'));
    const f = [];
    for (let t = 1; t <= years; t++) f.push((t === 1 ? get(a, 'general.first_year_effect') : 1.0) / (1 + r) ** t);
    return pyRound(Math.max(0.0, -cashflow(a, tasks, 'S1').npv) / pySum(f));
  }

  function mcInputs(a) {
    const out = [];
    for (const [g, items] of Object.entries(a)) {
      if (g.startsWith('_') || g === 'ai_native') continue;
      for (const [k, v] of Object.entries(items)) {
        if (v && typeof v === 'object' && 'min' in v) out.push([`${g}.${k}`, v.min, v.value, v.max]);
      }
    }
    return out;
  }

  const clone = (o) => JSON.parse(JSON.stringify(o));

  /* Монте-Карло по частям, чтобы страница оставалась отзывчивой: onChunk(done, partial) после каждой порции. */
  function monteCarlo(base, tasks, { runs = 10000, seed = 2026, pairs = ['S3/S0', 'S2/S0', 'S1/S0', 'S3/S1', 'S2/S1'], chunk = 250, onChunk } = {}) {
    const rnd = new PyRandom(seed);
    const inputs = mcInputs(base);
    const npv = Object.fromEntries(pairs.map((p) => [p, []]));
    const samples = Object.fromEntries(inputs.map(([p]) => [p, []]));
    let done = 0;
    return new Promise((resolve) => {
      function step() {
        const end = Math.min(runs, done + chunk);
        for (; done < end; done++) {
          const a = clone(base);
          for (const [path, lo, mode, hi] of inputs) {
            const [g, k] = path.split('.');
            const x = rnd.triangular(lo, hi, mode);
            a[g][k].value = x;
            samples[path].push(x);
          }
          for (const p of pairs) {
            const [s, b] = p.split('/');
            npv[p].push(cashflow(a, tasks, s, b).npv);
          }
        }
        if (onChunk) onChunk(done, npv);
        if (done < runs) (typeof setTimeout !== 'undefined' ? setTimeout(step, 0) : step());
        else resolve({ npv, samples, inputs });
      }
      step();
    });
  }

  function summary(xs) {
    const s = [...xs].sort((x, y) => x - y);
    const q = (p) => s[Math.min(s.length - 1, Math.trunc(p * s.length))];
    return { p5: q(0.05), p50: q(0.5), p95: q(0.95), mean: pyRound(pySum(xs) / xs.length),
             p_positive: pyRound(xs.filter((x) => x > 0).length / xs.length * 10000) / 10000, min: s[0], max: s[s.length - 1] };
  }

  const TEO = { pyRound, pySum, PyRandom, get, development, implementation, operations, cashflow, s1RequiredBenefit, mcInputs, monteCarlo, summary, clone };
  if (typeof module !== 'undefined' && module.exports) module.exports = TEO;
  else root.TEO = TEO;
})(typeof window !== 'undefined' ? window : this);
