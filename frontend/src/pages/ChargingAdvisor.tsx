import { useEffect, useState } from "react";
import { useLive, type State, type Decision } from "../live";
import { HealthScene } from "./BatteryTwin3D";
import { Plot } from "./PredictiveHealth";

export default function ChargingAdvisor() {
  const d = useLive();
  return (
    <main className="space-y-4">
      <h1 className="text-xl">Charging Advisor · software simulation only</h1>
      <p>
        No hardware connection. Illustrative limits and discharge PINN proxies,
        including extrapolation below 0.5C.
      </p>
      {d ? (
        <Advisor data={d} />
      ) : (
        <div className="card">
          Waiting for live pack · charging controls unavailable offline
        </div>
      )}
    </main>
  );
}
function Advisor({ data: d }: { data: State }) {
  const s = d.charging;
  const matched = {
    nominal_voltage: s.nominal_voltage,
    max_voltage: s.max_voltage,
    rated_current: s.max_current * 0.4,
    mode: "CC-CV",
  };
  const [form, set] = useState(matched);
  const [preview, show] = useState<Decision>();
  const [error, fail] = useState("");
  const [history, append] = useState<
    { time: number; requested: number; permitted: number; applied: number }[]
  >([]);
  useEffect(() => {
    if (s.active && s.last) {
      const { requested, permitted } = s.last;
      append((old) => [
        ...old.slice(-99),
        { time: d.sim_time, requested, permitted, applied: s.applied },
      ]);
    }
  }, [s, d.sim_time]);
  async function send(action: string) {
    fail("");
    try {
      const r = await fetch("http://localhost:8000/api/charging/" + action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: action === "stop" ? undefined : JSON.stringify(form),
      });
      if (!r.ok) throw Error("Check positive voltage and current inputs.");
      const result = await r.json();
      show(action === "evaluate" ? result : undefined);
    } catch (e) {
      fail(String(e));
    }
  }
  const result = preview ?? s.last;
  return (
    <>
      <div className="grid md:grid-cols-2 gap-4">
        <section className="card space-y-4">
          <h2>
            {d.scenario} · SOC {(100 * d.capacity.soc).toFixed(1)}% ·{" "}
            {s.active ? "Charging" : "Scenario mode"} · {s.applied.toFixed(3)} A
            applied
          </h2>
          <div className="flex gap-3 text-cyan-300">
            {Object.entries({
              Matched: matched,
              "Over-voltage": { ...matched, max_voltage: s.max_voltage * 1.1 },
              "Over-current": {
                ...matched,
                rated_current: s.max_current * 1.2,
              },
            }).map(([name, p]) => (
              <button
                key={name}
                onClick={() => {
                  set(p);
                  show(undefined);
                }}
              >
                {name}
              </button>
            ))}
          </div>
          {(["nominal_voltage", "max_voltage", "rated_current"] as const).map(
            (k) => (
              <label className="flex justify-between" key={k}>
                {k.replace("_", " ")} ({k === "rated_current" ? "A" : "V"})
                <input
                  type="number"
                  step="any"
                  className="bg-slate-800 w-32"
                  value={form[k]}
                  onChange={(e) => {
                    set({ ...form, [k]: Number(e.target.value) });
                    show(undefined);
                  }}
                />
              </label>
            ),
          )}
          <select
            className="bg-slate-800"
            value={form.mode}
            onChange={(e) => {
              set({ ...form, mode: e.target.value });
              show(undefined);
            }}
          >
            {["CC", "CC-CV", "variable-current"].map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
          <div className="flex gap-2">
            {["evaluate", "start", "stop"].map((a) => (
              <button
                className="rounded px-4 py-2 bg-cyan-900 capitalize"
                key={a}
                onClick={() => send(a)}
              >
                {a}
              </button>
            ))}
          </div>
          <p role="alert">{error}</p>
          {result && (
            <div>
              {preview ? "Evaluation snapshot" : "Last controller decision"} ·{" "}
              <strong
                className={
                  {
                    ALLOWED: "text-green-400",
                    RESTRICTED: "text-amber-400",
                    REJECTED: "text-red-400",
                  }[result.decision]
                }
              >
                {result.decision}
              </strong>
              <p>
                {result.permitted.toFixed(3)} A permitted /{" "}
                {result.requested.toFixed(3)} A requested
              </p>
              {result.reasons.map((r) => (
                <p key={r}>{r}</p>
              ))}
            </div>
          )}
        </section>
        <section className="card">
          Limiting cell · {result?.factor ?? "evaluate a profile"}
          <HealthScene cells={d.cells} selected={result?.limiting_cell ?? 0} />
        </section>
      </div>
      <section className="card">
        Charging current (A) by simulation second
        {history.length ? (
          <Plot
            data={history}
            axis="time"
            lines={["requested", "permitted", "applied"]}
          />
        ) : (
          <p>Start charging to record samples.</p>
        )}
      </section>
    </>
  );
}
