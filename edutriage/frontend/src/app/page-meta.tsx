import * as React from "react";

export interface Crumb {
  label: string;
  to?: string;
}

const CrumbContext = React.createContext<{ crumbs: Crumb[]; setCrumbs: (c: Crumb[]) => void } | null>(null);

export function CrumbProvider({ children }: { children: React.ReactNode }) {
  const [crumbs, setCrumbs] = React.useState<Crumb[]>([]);
  const value = React.useMemo(() => ({ crumbs, setCrumbs }), [crumbs]);
  return <CrumbContext.Provider value={value}>{children}</CrumbContext.Provider>;
}

export function useCrumbState() {
  const ctx = React.useContext(CrumbContext);
  if (!ctx) throw new Error("CrumbProvider missing");
  return ctx.crumbs;
}

/** Sets the breadcrumb trail and the document title for the current page. */
export function usePageMeta(crumbs: Crumb[]) {
  const ctx = React.useContext(CrumbContext);
  const key = crumbs.map((c) => `${c.label}|${c.to ?? ""}`).join("/");
  React.useEffect(() => {
    ctx?.setCrumbs(crumbs);
    const last = crumbs[crumbs.length - 1]?.label;
    document.title = last ? `${last} · EduTriage` : "EduTriage";
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}
