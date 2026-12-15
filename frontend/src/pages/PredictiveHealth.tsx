import {
  Legend,
  LineChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AppState } from "../App";
import { shade, useLive } from "../live";

export function Plot({
  data,
  axis,
  lines,
}: {
  data: object[];
  axis: string;
  lines: string[];
}) {
  return (
    <ResponsiveContainer width="100%" height={225}>
      <LineChart data={data}>
        <XAxis dataKey={axis} />
        <YAxis
          domain={["auto", "auto"]}
          width={75}
          tickFormatter={(n) => Number(n).toFixed(3)}
        />
        <Tooltip contentStyle={{ background: "#101827" }} />
        <Legend />
        {lines.map((key, i) => (
          <Line
            key={key}
            dataKey={key}
            stroke={["#34d399", "#60a5fa", "#fb923c", "#c084fc", "#f472b6"][i]}
            dot={false}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
const pct = (x: number) => (100 * x).toFixed(3) + "%";
export default function PredictiveHealth({
  state,
  setSelectedCell,
}: {
  state: AppState;
  setSelectedCell: (id: number) => void;
}) {
  const d = useLive();
  if (!d)
    return (
      <div className="card">
        Live engine unavailable · replay SOH
        <div className="grid grid-cols-10 gap-1">
          {state.pack?.cells.map((c) => (
            <button
              key={c.cell_id}
              onClick={() => setSelectedCell(c.cell_id)}
              style={{ background: shade(c.capacity_retention_soh) }}
            >
              {c.cell_id} · {pct(c.capacity_retention_soh)}
            </button>
          ))}
        </div>
        Forecasts require a live connection.
      </div>
    );
  const p = d.capacity,
    c = d.cells[state.selectedCell - 1] ?? d.cells[0],
    i = c.cell_id - 1;
  const volts = d.cells.map((x) => x.voltage),
    temps = d.cells.map((x) => x.T_C);
  const history = p.trend.map(({ cycle }, j) => ({
    cycle,
    history: d.cell_history_soh[j][i],
  }));
  const future =
    d.forecasts.gru?.[i]?.map((_, j) => ({
      cycle: p.cycle_count + j + 1,
      ...Object.fromEntries(
        Object.entries(d.forecasts).map(([k, v]) => [k, v[i][j]]),
      ),
    })) ?? [];
  const alerts = d.cells.filter(
    (x) => x.risk !== "normal" || x.band !== "Good",
  );
  return (
    <main className="space-y-4">
      <h1 className="text-xl">
        Virtual BMS · {d.scenario} · {d.series}S{d.parallel}P · simulated
      </h1>
      <div className="grid md:grid-cols-3 gap-3">
        {[
          ["SOC proxy", pct(p.soc)],
          ["Mean SOH", pct(p.mean_soh)],
          ["Cycles", p.cycle_count],
          [
            "Usable / original",
            p.capacity_ah.toFixed(3) +
              " / " +
              p.original_ah.toFixed(3) +
              " Ah · " +
              p.energy_wh.toFixed(1) +
              " Wh",
          ],
          ["SOH σ / range", pct(p.std_soh) + " / " + pct(p.spread)],
          [
            "PINN temperature · target below " + p.watch_C + " °C",
            Math.min(...temps) + " – " + Math.max(...temps) + " °C",
          ],
        ].map(([label, value]) => (
          <div className="card" key={label}>
            <small>{label}</small>
            <div className="text-lg text-cyan-300">{value}</div>
          </div>
        ))}
      </div>
      <div className="grid xl:grid-cols-2 gap-4">
        <section className="card">
          Cell SOH · select a cell
          <div
            className="grid gap-1 my-3"
            style={{
              gridTemplateColumns:
                "repeat(" + Math.ceil(Math.sqrt(d.cells.length)) + ",1fr)",
            }}
          >
            {d.cells.map((x) => (
              <button
                key={x.cell_id}
                className="rounded py-2 text-xs"
                onClick={() => setSelectedCell(x.cell_id)}
                style={{
                  background: shade(x.soh),
                  outline: x === c ? "2px solid white" : "",
                }}
                title={pct(x.soh) + " · " + x.voltage.toFixed(3) + " V"}
              >
                {x.cell_id}
                <br />
                {(x.soh * 100).toFixed(1)}%
              </button>
            ))}
          </div>
          <span className="bg-amber-950 text-amber-200 p-1">
            {alerts.length} flagged
          </span>{" "}
          · Cell {c.cell_id} · {c.band} · {c.risk} · {c.T_C} °C
        </section>
        <section className="card">
          Cell voltage proxy (V) · Δ{" "}
          {((Math.max(...volts) - Math.min(...volts)) * 1000).toFixed(1)} mV
          <Plot data={d.cells} axis="cell_id" lines={["voltage"]} />
          Mean SOH by cycle (fraction)
          <Plot data={p.trend} axis="cycle" lines={["soh"]} />
        </section>
      </div>
      <section className="card">
        Cell {c.cell_id} · SOH by cycle (fraction) · synthetic forecast
        {future.length ? (
          <Plot
            data={[...history, ...future]}
            axis="cycle"
            lines={["history", "lstm", "gru", "linear", "persistence"]}
          />
        ) : (
          <p>Collecting cycles ({p.cycle_count}/8)</p>
        )}
      </section>
    </main>
  );
}
