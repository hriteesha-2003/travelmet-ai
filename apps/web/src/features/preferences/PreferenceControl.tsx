import { ToggleChip } from "@/design-system/primitives/chip";
import { RadioCard, RadioCardGroup } from "@/design-system/primitives/radio-card";
import { ChoiceChips } from "@/features/trips/ChoiceChips";
import {
  INTERESTS,
  LIMITS,
  PACES,
  STAY_TIERS,
  STYLES,
  TRANSPORTS,
  type Pace,
  type StayTier,
} from "@/features/trips/rules";
import { INTEREST_LABEL, PACE_LABEL, STAY_LABEL, STYLE_LABEL, TRANSPORT_LABEL } from "@/features/trips/trip-form";
import type { Preferences } from "@/lib/api/generated";

import {
  ACCESS_FLAGS,
  ACCESS_LABEL,
  BAND_LABEL,
  BAND_MULTIPLE,
  BUDGET_BANDS,
  type BudgetBand,
  type PreferenceField,
} from "./preferences";

type Props = {
  field: PreferenceField;
  value: Required<Preferences>;
  onChange: (next: Required<Preferences>) => void;
  labelledBy: string;
  describedBy?: string;
};

function MultiChips<T extends string>({
  options,
  labels,
  value,
  onChange,
  max,
  labelledBy,
  describedBy,
}: {
  options: readonly T[];
  labels: Record<T, string>;
  value: T[];
  onChange: (next: T[]) => void;
  max?: number;
  labelledBy: string;
  describedBy?: string;
}) {
  const full = max !== undefined && value.length >= max;
  return (
    <div role="group" aria-labelledby={labelledBy} aria-describedby={describedBy} className="flex flex-wrap gap-2">
      {options.map((option) => {
        const on = value.includes(option);
        return (
          <ToggleChip
            key={option}
            pressed={on}
            disabled={full && !on}
            onPressedChange={(pressed) => onChange(pressed ? [...value, option] : value.filter((v) => v !== option))}
          >
            {labels[option]}
          </ToggleChip>
        );
      })}
    </div>
  );
}

/** The control for one preference: chips where several apply, cards or chips for one. */
export function PreferenceControl({ field, value, onChange, labelledBy, describedBy }: Props) {
  const set = <K extends PreferenceField>(key: K, v: Required<Preferences>[K]) => onChange({ ...value, [key]: v });
  const aria = { "aria-labelledby": labelledBy, "aria-describedby": describedBy };
  switch (field) {
    case "styles":
      return (
        <MultiChips
          options={STYLES}
          labels={STYLE_LABEL}
          value={value.styles}
          onChange={(v) => set("styles", v)}
          labelledBy={labelledBy}
          describedBy={describedBy}
        />
      );
    case "interests":
      return (
        <MultiChips
          options={INTERESTS}
          labels={INTEREST_LABEL}
          value={value.interests}
          onChange={(v) => set("interests", v)}
          max={LIMITS.maxInterests}
          labelledBy={labelledBy}
          describedBy={describedBy}
        />
      );
    case "access_flags":
      return (
        <MultiChips
          options={ACCESS_FLAGS}
          labels={ACCESS_LABEL}
          value={value.access_flags}
          onChange={(v) => set("access_flags", v)}
          labelledBy={labelledBy}
          describedBy={describedBy}
        />
      );
    case "budget_band":
      return (
        <RadioCardGroup {...aria} value={value.budget_band ?? ""} onValueChange={(v) => set("budget_band", v as BudgetBand)}>
          {BUDGET_BANDS.map((b) => (
            <RadioCard
              key={b}
              value={b}
              title={BAND_LABEL[b].title}
              description={`${BAND_LABEL[b].description}: ${BAND_MULTIPLE[b]} × the cheapest plan`}
            />
          ))}
        </RadioCardGroup>
      );
    case "stay_tier":
      return (
        <RadioCardGroup {...aria} value={value.stay_tier ?? ""} onValueChange={(v) => set("stay_tier", v as StayTier)}>
          {STAY_TIERS.map((s) => (
            <RadioCard key={s} value={s} title={STAY_LABEL[s].title} description={STAY_LABEL[s].description} />
          ))}
        </RadioCardGroup>
      );
    case "pace":
      return (
        <RadioCardGroup {...aria} value={value.pace ?? ""} onValueChange={(v) => set("pace", v as Pace)}>
          {PACES.map((p) => (
            <RadioCard key={p} value={p} title={PACE_LABEL[p].title} description={PACE_LABEL[p].description} />
          ))}
        </RadioCardGroup>
      );
    case "transport":
      return (
        <ChoiceChips
          aria-labelledby={labelledBy}
          aria-describedby={describedBy}
          options={TRANSPORTS}
          labels={TRANSPORT_LABEL}
          value={value.transport}
          onChange={(t) => set("transport", t)}
        />
      );
  }
}
