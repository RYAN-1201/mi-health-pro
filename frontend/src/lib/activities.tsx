import type { ReactElement } from "react";
import { IconBike, IconDumbbell, IconRun, IconSwim, IconWalk } from "../components/Icons";

type IconComponent = (props: { size?: number; className?: string }) => ReactElement;

export type ActivityMeta = {
  label: string;
  icon: IconComponent;
  color: string;
  recognised: boolean;
};

/**
 * Xiaomi reports sport types as opaque keys (``outdoor_riding``,
 * ``indoor_running``...). There is no documented enum, so rules are ordered
 * from specific to generic and matched as substrings. Anything unrecognised is
 * humanised and surfaced as-is rather than mislabelled.
 */
const RULES: { keys: string[]; label: string; icon: IconComponent; color: string }[] = [
  { keys: ["open_water", "outdoor_swim", "swim"], label: "游泳", icon: IconSwim, color: "#32ADE6" },
  { keys: ["indoor_riding", "indoor_cycling", "spinning", "spin"], label: "室内骑行", icon: IconBike, color: "#FF9F0A" },
  { keys: ["outdoor_riding", "outdoor_cycling", "cycling", "bike", "riding"], label: "户外骑行", icon: IconBike, color: "#FF9F0A" },
  { keys: ["indoor_running", "treadmill"], label: "跑步机", icon: IconRun, color: "#34C759" },
  { keys: ["trail_running"], label: "越野跑", icon: IconRun, color: "#34C759" },
  { keys: ["outdoor_running", "running", "run"], label: "户外跑步", icon: IconRun, color: "#34C759" },
  { keys: ["outdoor_walking", "walking", "walk"], label: "步行", icon: IconWalk, color: "#34C759" },
  { keys: ["hiking", "hike", "climb"], label: "徒步", icon: IconWalk, color: "#30B15E" },
  { keys: ["strength", "weight_train", "free_train", "dumbbell"], label: "力量训练", icon: IconDumbbell, color: "#FF3B30" },
  { keys: ["yoga", "pilates", "stretch"], label: "瑜伽", icon: IconDumbbell, color: "#AF52DE" },
  { keys: ["elliptical", "rowing", "stair", "jump_rope", "rope"], label: "器械训练", icon: IconDumbbell, color: "#FF3B30" },
  { keys: ["basketball", "football", "soccer", "volleyball", "badminton", "tennis", "golf", "boxing", "skate", "ski"], label: "球类与技巧", icon: IconRun, color: "#5E5CE6" },
  { keys: ["dance", "dancing"], label: "舞蹈", icon: IconRun, color: "#AF52DE" },
];

function humanise(key: string): string {
  const text = key.replace(/[_-]+/g, " ").trim();
  if (!text) return "运动";
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function activityMeta(type: string): ActivityMeta {
  const key = (type || "").toLowerCase();
  for (const rule of RULES) {
    if (rule.keys.some((token) => key.includes(token))) {
      return { label: rule.label, icon: rule.icon, color: rule.color, recognised: true };
    }
  }
  return { label: humanise(type), icon: IconRun, color: "#8E8E93", recognised: false };
}
