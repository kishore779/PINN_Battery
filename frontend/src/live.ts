import {
  createContext,
  createElement,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
export const liveApi = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
export type Finding = {
  cell_id: number;
  status: "Healthy" | "Warning" | "Abnormal";
  score: number;
  reasons: string[];
};
export type Fault = {
  cell_id: number;
  kind: string;
  onset_s: number;
  severity: number;
  seed: number;
  active: boolean;
};
export const anomalyColor = {
  Healthy: "#166245",
  Warning: "#935d20",
  Abnormal: "#a22740",
};
export type LiveCell = {
  current_A: number;
  soc: number;
  ecm_T_C: number;
  heat_W: number;
  resistance: number;
  capacity_ah: number;
  sigma_r_MPa: number;
  sigma_t_MPa: number;
  anomaly_status: Finding["status"];
  cell_id: number;
  row: number;
  col: number;
  soh: number;
  voltage: number;
  T_C: number;
  risk: string;
  c_surface_pct: number;
  degradation: number;
  q0_ah: number;
  eff_c_rate: number;
  band: string;
};
export type Decision = {
  decision: "ALLOWED" | "RESTRICTED" | "REJECTED";
  requested: number;
  permitted: number;
  reasons: string[];
  limiting_cell: number;
  factor: string;
};
export type State = {
  anomaly: Finding[];
  faults: Fault[];
  charging: {
    history: {
      time: number;
      requested: number;
      permitted: number;
      applied: number;
    }[];
    active: boolean;
    phase: string;
    applied: number;
    last: Decision | null;
    nominal_voltage: number;
    max_voltage: number;
    max_current: number;
  };
  series: number;
  parallel: number;
  scenario: string;
  sim_time: number;
  simulation_seconds: number;
  seed: number;
  ambient_C: number;
  cooling: number;
  running: boolean;
  cells: LiveCell[];
  cell_history_soh: number[][];
  forecasts: Record<string, number[][]>;
  capacity: {
    cycle_count: number;
    original_ah: number;
    capacity_ah: number;
    energy_wh: number;
    mean_soh: number;
    std_soh: number;
    spread: number;
    soc: number;
    watch_C: number;
    trend: { cycle: number; soh: number }[];
  };
};
const PackContext = createContext<{ live?: State; demo?: State }>({});
export function useLive() {
  return useContext(PackContext).live;
}
export function usePackData() {
  const { live, demo } = useContext(PackContext);
  return { data: live ?? demo, online: !!live };
}
export function LiveProvider({ children }: { children: ReactNode }) {
  const [data, set] = useState<State>();
  const [demo, setDemo] = useState<State>();
  useEffect(() => {
    const controller = new AbortController();
    fetch("/demo/demo_live_pack.json", { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : undefined))
      .then(setDemo)
      .catch(() => {});
    return () => controller.abort();
  }, []);
  useEffect(() => {
    let active = true,
      ws: WebSocket,
      timer: number;
    function open() {
      ws = new WebSocket(liveApi.replace(/^http/, "ws") + "/ws/pack");
      ws.onmessage = (e) => {
        if (active) set(JSON.parse(e.data));
      };
      ws.onclose = () => {
        if (active) {
          set(undefined);
          timer = window.setTimeout(open, 3000);
        }
      };
    }
    open();
    return () => {
      active = false;
      clearTimeout(timer);
      ws.close();
    };
  }, []);
  return createElement(
    PackContext.Provider,
    { value: { live: data, demo } },
    children,
  );
}
export const shade = (h: number) =>
  "hsl(" + Math.max(0, Math.min(155, (h - 0.8) * 775)) + ",65%,37%)";
