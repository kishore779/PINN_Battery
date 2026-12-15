import { useEffect, useState } from "react";
import { liveApi, useLive, type State } from "../live";

type Run = {
  id: string;
  created_at: string;
  config: { scenario: string; series: number; parallel: number; seed: number };
};
export default function ScenarioControl() {
  const live = useLive();
  return live ? (
    <Controls initial={live} current={live} />
  ) : (
    <section className="card">
      <h2>Scenario Control</h2>
      <p>DEMO DATA · connect FastAPI to run scenarios and download reports.</p>
    </section>
  );
}
function Controls({ initial, current }: { initial: State; current: State }) {
  const [settings, set] = useState({
    series: initial.series,
    parallel: initial.parallel,
    ambient_C: initial.ambient_C,
    initial_soc: 0.6,
    cooling: initial.cooling,
    seed: initial.seed,
    steps: 30,
    c_rate: 1,
  });
  const [scenario, select] = useState(initial.scenario);
  const [drive, setDrive] = useState("CC");
  const [charging, setCharging] = useState(false);
  const [mode, setMode] = useState("CC-CV");
  const [rated, setRated] = useState(1.2);
  const [nominal, setNominal] = useState<number>();
  const [maximum, setMaximum] = useState<number>();
  const [runs, setRuns] = useState<Run[]>([]);
  const [chosen, choose] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    fetch(liveApi + "/api/scenarios/runs", { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : []))
      .then(setRuns)
      .catch(() => {});
    return () => controller.abort();
  }, []);
  async function action(path: string, body: object) {
    fail("");
    setBusy(true);
    try {
      const r = await fetch(liveApi + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const result = await r.json();
      if (!r.ok)
        throw Error(
          typeof result.detail === "string"
            ? result.detail
            : "Check topology, SOC, charge settings and run length.",
        );
      if (result.id) {
        setRuns((list) => [result, ...list]);
        choose(result.id);
      }
    } catch (e) {
      fail(String(e));
    } finally {
      setBusy(false);
    }
  }
  const fieldLabels = {
    series: "Series groups",
    parallel: "Cells in parallel",
    ambient_C: "Ambient (°C)",
    initial_soc: "Initial SOC (0–1)",
    cooling: "Cooling factor",
    seed: "Seed",
    steps: "Saved run steps",
    c_rate: "Discharge demand (C)",
  };
  const charger = {
    nominal_voltage: nominal ?? settings.series * 3.6,
    max_voltage: maximum ?? settings.series * 4.2,
    rated_current: rated,
    mode,
  };
  return (
    <section className="card space-y-3">
      <h2 className="text-lg">Scenario Control</h2>
      <p className="text-sm text-slate-400">
        Run saves a repeatable trace and starts a separate live session with the
        same configuration.
      </p>
      <div className="grid md:grid-cols-3 gap-3">
        {(Object.keys(settings) as Array<keyof typeof settings>).map((k) => (
          <label key={k} className="flex flex-col">
            {fieldLabels[k]}
            <input
              className="rounded bg-slate-800 p-1"
              type="number"
              step="any"
              value={settings[k]}
              onChange={(e) =>
                set({ ...settings, [k]: Number(e.target.value) })
              }
            />
          </label>
        ))}
        <label className="flex flex-col">
          Scenario{" "}
          <select
            className="bg-slate-800 p-1"
            value={scenario}
            onChange={(e) => select(e.target.value)}
          >
            {["S1", "S2", "S3", "S4", "S5", "S6"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col">
          Discharge profile{" "}
          <select
            className="bg-slate-800 p-1"
            value={drive}
            onChange={(e) => setDrive(e.target.value)}
          >
            {["CC", "urban"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        <input
          type="checkbox"
          checked={charging}
          onChange={(e) => setCharging(e.target.checked)}
        />{" "}
        Attach simulated charger
      </label>
      {charging && (
        <div className="grid md:grid-cols-4 gap-3">
          <label>
            Mode{" "}
            <select
              className="bg-slate-800 p-1"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            >
              {["CC", "CC-CV", "variable-current"].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <label>
            Nominal (V){" "}
            <input
              className="bg-slate-800 w-full"
              type="number"
              value={Number(charger.nominal_voltage.toFixed(2))}
              onChange={(e) => setNominal(Number(e.target.value))}
            />
          </label>
          <label>
            Maximum (V){" "}
            <input
              className="bg-slate-800 w-full"
              type="number"
              value={Number(charger.max_voltage.toFixed(2))}
              onChange={(e) => setMaximum(Number(e.target.value))}
            />
          </label>
          <label>
            Rated (A){" "}
            <input
              className="bg-slate-800 w-full"
              type="number"
              value={rated}
              onChange={(e) => setRated(Number(e.target.value))}
            />
          </label>
        </div>
      )}
      <div className="flex flex-wrap gap-3 items-center">
        <button
          disabled={busy}
          className="rounded bg-cyan-900 px-3 py-2"
          onClick={() =>
            action("/api/scenarios/run?activate=true", {
              ...settings,
              scenario,
              discharge_profile: drive,
              charger: charging ? charger : null,
            })
          }
        >
          {busy ? "Working…" : "Run and save"}
        </button>
        <button
          disabled={busy}
          onClick={() =>
            action("/api/live/control", { running: !current.running })
          }
        >
          {current.running ? "Pause live" : "Resume live"}
        </button>
        <button
          disabled={busy}
          onClick={() => action("/api/live/control", { reset: true })}
        >
          Reset live
        </button>
        <select
          aria-label="Saved runs"
          className="bg-slate-800 max-w-72"
          value={chosen}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="">Select saved run</option>
          {runs.map((r) => (
            <option key={r.id} value={r.id}>
              {r.config.scenario} · {r.config.series}S{r.config.parallel}P ·
              seed {r.config.seed} · {r.created_at.slice(0, 16)}
            </option>
          ))}
        </select>
        {chosen && (
          <a
            className="text-cyan-300"
            href={liveApi + "/api/report?run_id=" + encodeURIComponent(chosen)}
          >
            Download Report
          </a>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
