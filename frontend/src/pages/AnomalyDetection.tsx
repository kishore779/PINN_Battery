import { useEffect, useState } from "react";
import {
  Area,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AppState } from "../App";
import { anomalyColor, liveApi, usePackData, type Finding } from "../live";
import { fetchLocalization } from "../api";
import type { LocalizationRow } from "../types";

type Signal = { value: number; mean: number; std: number; residual: number };
type Sample = { time_s: number; signals: Record<string, Signal> };
type Metrics = Record<
  string,
  {
    precision: number;
    recall: number;
    f1: number;
    false_alarm_rate: number;
    mean_detection_s: number | null;
    top1: number;
    top3: number;
    missed_runs: number;
  }
>;

export default function AnomalyDetection({
  state,
  setSelectedCell,
}: {
  state: AppState;
  setSelectedCell: (id: number) => void;
}) {
  const { data: live, online } = usePackData();
  const [metrics, setMetrics] = useState<Metrics>({});
  const [legacy, setLegacy] = useState<LocalizationRow[]>([]);
  const [samples, setSamples] = useState<Sample[]>([]);
  const [signal, setSignal] = useState("T_C");
  const id = state.selectedCell;
  const time = live?.sim_time;
  useEffect(() => {
    fetch("/demo/anomaly_eval.json")
      .then((r) => r.json())
      .then((r) => setMetrics(r.metrics))
      .catch(() => {});
    fetchLocalization()
      .then(setLegacy)
      .catch(() => {});
  }, []);
  useEffect(() => {
    if (!online) {
      const controller = new AbortController();
      fetch("/demo/demo_residuals.json", { signal: controller.signal })
        .then((r) => r.json())
        .then((r) => setSamples(r.cell_id === id ? r.samples : []))
        .catch(() => {});
      return () => controller.abort();
    }
    if (time === undefined) return;
    const ac = new AbortController();
    fetch(liveApi + "/api/anomaly/cell/" + id + "/residuals", {
      signal: ac.signal,
    })
      .then((r) => (r.ok ? r.json() : []))
      .then(setSamples)
      .catch(() => {});
    return () => ac.abort();
  }, [id, time, online]);
  const ranked = [...(live?.anomaly ?? [])].sort((a, b) => b.score - a.score);
  const chart = samples.flatMap(({ time_s, signals }) => {
    const p = signals[signal];
    return p
      ? [
          {
            time_s,
            value: p.value,
            mean: p.mean,
            band: [p.mean - p.std, p.mean + p.std],
            residual: p.residual,
          },
        ]
      : [];
  });
  const old = legacy
    .filter((x) => x.scenario_instance_id === state.selectedScenario)
    .sort((a, b) => b.signal_anomaly_score - a.signal_anomaly_score);
  const row = (x: Finding) => (
    <li key={x.cell_id}>
      <button
        className="text-cyan-300"
        onClick={() => setSelectedCell(x.cell_id)}
      >
        Cell {x.cell_id}
      </button>{" "}
      · {x.status} · {x.score.toFixed(2)}
      <small className="block text-slate-400">{x.reasons.join(" · ")}</small>
    </li>
  );
  return (
    <main className="space-y-4">
      <h1 className="text-xl">
        Anomaly Detection {online ? "" : "· DEMO DATA"}
      </h1>
      {live ? (
        <div className="grid lg:grid-cols-2 gap-4">
          <section className="card">
            <h2>{online ? "Live" : "Recorded"} cell status</h2>
            <div
              className="mt-3 grid gap-1"
              style={{
                gridTemplateColumns:
                  "repeat(" +
                  Math.ceil(Math.sqrt(live.cells.length)) +
                  ",minmax(0,1fr))",
              }}
            >
              {live.cells.map((c) => (
                <button
                  key={c.cell_id}
                  className="rounded p-1 text-xs"
                  title={c.anomaly_status}
                  style={{
                    background: anomalyColor[c.anomaly_status],
                    outline: c.cell_id === id ? "2px solid white" : undefined,
                  }}
                  onClick={() => setSelectedCell(c.cell_id)}
                >
                  {c.cell_id}
                </button>
              ))}
            </div>
            <p className="mt-3 text-xs">
              Green Healthy · Amber Warning · Red Abnormal
            </p>
          </section>
          <section className="card">
            <h2>Highest scores</h2>
            <ol className="space-y-2">{ranked.slice(0, 8).map(row)}</ol>
          </section>
          <section className="card lg:col-span-2">
            <h2>Cell {id} · healthy mean ± one standard deviation</h2>
            <select
              className="bg-slate-800 my-2"
              value={signal}
              onChange={(e) => setSignal(e.target.value)}
            >
              {[
                "T_C",
                "voltage",
                "soc",
                "heat_W",
                "stress_MPa",
                "diffusion_residual",
                "thermal_residual",
              ].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            {!chart.length && (
              <p>No residual samples for this cell in the capture.</p>
            )}
            <ResponsiveContainer width="100%" height={235}>
              <ComposedChart data={chart}>
                <XAxis
                  dataKey="time_s"
                  tickFormatter={(x) => Number(x).toFixed(0)}
                  unit=" s"
                />
                <YAxis domain={["auto", "auto"]} />
                <Tooltip contentStyle={{ background: "#101827" }} />
                <Area
                  dataKey="band"
                  name="Healthy band"
                  stroke="none"
                  fill="#1e5b76"
                  isAnimationActive={false}
                />
                <Line
                  dataKey="mean"
                  stroke="#38bdf8"
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  dataKey="value"
                  stroke="#fbbf24"
                  dot={false}
                  isAnimationActive={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </section>
        </div>
      ) : (
        <p>
          Connect the live engine for cell status, reference bands and
          physics-based faults.
        </p>
      )}
      <section className="card overflow-x-auto">
        <h2>Held-out simulated fault sweep</h2>
        <table className="w-full text-sm text-left">
          <thead>
            <tr>
              {[
                "Detector",
                "Precision",
                "Recall",
                "F1",
                "False alarms",
                "Mean delay",
                "Top 1",
                "Top 3",
                "Missed runs",
              ].map((k) => (
                <th key={k} className="pr-3">
                  {k}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(metrics).map(([k, m]) => (
              <tr key={k}>
                <td>{k}</td>
                {[m.precision, m.recall, m.f1, m.false_alarm_rate].map(
                  (v, i) => (
                    <td key={i}>{(100 * v).toFixed(1)}%</td>
                  ),
                )}
                <td>
                  {m.mean_detection_s === null
                    ? "—"
                    : m.mean_detection_s.toFixed(1) + " s"}
                </td>
                <td>{(m.top1 * 100).toFixed(1)}%</td>
                <td>{(m.top3 * 100).toFixed(1)}%</td>
                <td>{m.missed_runs}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="card">
        <h2>Phase I precomputed signal-statistics baseline</h2>
        {old.length ? (
          <ol>
            {old.slice(0, 8).map((x) => (
              <li key={x.cell_id}>
                Cell {x.cell_id} · {x.signal_anomaly_score.toFixed(3)}
              </li>
            ))}
          </ol>
        ) : (
          <p>No saved baseline rows for this replay scenario.</p>
        )}
        {live && (
          <p>
            Median-temperature baseline ranks the current pack’s PINN
            temperature deviations in the live state.
          </p>
        )}
      </section>
    </main>
  );
}
