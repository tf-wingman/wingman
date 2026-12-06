type Metric = {
  code: string;
  value: number | null;
  unit: string;
  state: string;
  reporting_count: number | null;
  eligible_count: number | null;
  drill_down: { route: string; query: object } | null;
};
function tokens(
  code: string,
  value: number | null,
  reporting: number,
  eligible: number,
): Metric {
  return {
    code,
    value,
    unit: "tokens",
    state:
      eligible === reporting ? "measured" : reporting ? "partial" : "missing",
    reporting_count: reporting,
    eligible_count: eligible,
    drill_down: null,
  };
}
const daily = Array.from({ length: 7 }, (_, index) => ({
  date: `2026-12-0${index + 1}`,
  metrics:
    index === 0
      ? [
          tokens("input_tokens", 1_200_000, 1, 2),
          tokens("output_tokens", 600_000, 1, 2),
          tokens("total_tokens", 1_800_000, 1, 2),
        ]
      : index === 1
        ? [
            tokens("input_tokens", null, 0, 1),
            tokens("output_tokens", null, 0, 1),
            tokens("total_tokens", null, 0, 1),
          ]
        : [
            tokens("input_tokens", 0, 0, 0),
            tokens("output_tokens", 0, 0, 0),
            tokens("total_tokens", 0, 0, 0),
          ],
}));

export const commander = {
  deployment: { id: "fleet", label: "Test fleet" },
  as_of: "2026-12-07T08:00:00Z",
  metrics: [
    {
      code: "agent_count",
      value: 32,
      unit: "agents",
      state: "measured",
      reporting_count: null,
      eligible_count: null,
      drill_down: { route: "/instances", query: {} },
    },
    {
      code: "reachable_node_count",
      value: 2,
      unit: "nodes",
      state: "measured",
      reporting_count: null,
      eligible_count: null,
      drill_down: { route: "/nodes", query: {} },
    },
    tokens("input_tokens_7d", 1_200_000, 1, 3),
    tokens("output_tokens_7d", 600_000, 1, 3),
    tokens("total_tokens_7d", 1_800_000, 1, 3),
  ],
  daily,
};
