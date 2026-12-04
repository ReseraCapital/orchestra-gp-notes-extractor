import { create } from "zustand";

interface UiState {
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
}

export const useUiStore = create<UiState>(set => ({
  sidebarCollapsed: localStorage.getItem("sidebar_collapsed") === "true",
  toggleSidebar: () =>
    set(s => {
      const next = !s.sidebarCollapsed;
      localStorage.setItem("sidebar_collapsed", String(next));
      return { sidebarCollapsed: next };
    }),
}));
