import {
  BookOpen,
  ClipboardCheck,
  Database,
  FlaskConical,
  GitCompareArrows,
  History,
  Inbox,
  Layers,
  LineChart,
  MessageCircleQuestion,
  PlayCircle,
  ServerCog,
  Settings2,
  Tags,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "@/api/types";

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  roles: Role[];
  end?: boolean;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Tutor",
    items: [
      { label: "Ask", to: "/ask", icon: MessageCircleQuestion, roles: ["student", "teacher", "researcher"] },
      { label: "History", to: "/history", icon: History, roles: ["student", "teacher", "researcher"] },
    ],
  },
  {
    label: "Teaching",
    items: [
      { label: "Reviews", to: "/reviews", icon: Inbox, roles: ["teacher"] },
      { label: "Insights", to: "/insights", icon: LineChart, roles: ["teacher"] },
    ],
  },
  {
    label: "Research",
    items: [
      { label: "Experiments", to: "/research/experiments", icon: FlaskConical, roles: ["researcher"] },
      { label: "Compare", to: "/research/compare", icon: GitCompareArrows, roles: ["researcher"] },
      { label: "Playground", to: "/research/playground", icon: PlayCircle, roles: ["researcher"] },
      { label: "Datasets", to: "/research/datasets", icon: Database, roles: ["researcher"] },
      { label: "Systems", to: "/research/systems", icon: Settings2, roles: ["researcher"] },
      { label: "Annotation tasks", to: "/research/annotation", icon: Tags, roles: ["researcher"] },
    ],
  },
  {
    label: "Curriculum",
    items: [
      { label: "Textbooks", to: "/textbooks", icon: BookOpen, roles: ["teacher", "researcher"] },
      { label: "Corpus versions", to: "/corpus-versions", icon: Layers, roles: ["researcher"] },
    ],
  },
  {
    label: "Annotate",
    items: [{ label: "My tasks", to: "/annotate", icon: ClipboardCheck, roles: ["annotator", "researcher", "teacher"] }],
  },
  {
    label: "System",
    items: [{ label: "System health", to: "/admin/system", icon: ServerCog, roles: ["researcher"] }],
  },
];

export function navFor(role: Role): NavGroup[] {
  return NAV.map((g) => ({
    ...g,
    items: g.items.filter((i) => role === "admin" || i.roles.includes(role)),
  })).filter((g) => g.items.length > 0);
}

