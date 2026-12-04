/**
 * Excel-style Set Filter for AG Grid Community v35.
 *
 * Uses the v31+ custom filter API:
 *   - props.model / props.onModelChange for state
 *   - useGridFilter({ doesFilterPass }) to register the filter logic
 *
 * Model shape: string[] (selected values) or null (all selected = no filter).
 */
import { useCallback, useMemo, useState } from "react";
import { useGridFilter } from "ag-grid-react";
import type { CustomFilterProps } from "ag-grid-react";

export default function SetFilter(props: CustomFilterProps<any, any, string[]>) {
  const { model, onModelChange, api, colDef } = props;
  const field = colDef.field!;

  // All unique values in this column.
  const allValues = useMemo<string[]>(() => {
    const set = new Set<string>();
    api.forEachNode(node => {
      if (node.data) {
        const raw = node.data[field];
        set.add(raw == null || raw === "" ? "(Blank)" : String(raw));
      }
    });
    return Array.from(set).sort((a, b) =>
      a === "(Blank)" ? 1 : b === "(Blank)" ? -1 : a.localeCompare(b),
    );
  }, [api, field]);

  // Currently selected values — derived from model.
  const selected = useMemo<Set<string>>(
    () => (model ? new Set(model) : new Set(allValues)),
    [model, allValues],
  );

  const [search, setSearch] = useState("");
  const visible = useMemo(() => {
    if (!search) return allValues;
    const q = search.toLowerCase();
    return allValues.filter(v => v.toLowerCase().includes(q));
  }, [allValues, search]);

  // Register doesFilterPass with AG Grid via the hook.
  const doesFilterPass = useCallback(
    (params: { data: any }) => {
      const raw = params.data[field];
      const v = raw == null || raw === "" ? "(Blank)" : String(raw);
      // model === null means "no filter" = everything passes.
      if (!model) return true;
      return new Set(model).has(v);
    },
    [field, model],
  );
  useGridFilter({ doesFilterPass });

  // Helpers that call onModelChange to update the model.
  const toggle = useCallback(
    (v: string) => {
      const next = new Set(selected);
      next.has(v) ? next.delete(v) : next.add(v);
      // If everything is selected again, clear the filter (model = null).
      onModelChange(next.size === allValues.length ? null : Array.from(next));
    },
    [selected, allValues, onModelChange],
  );

  const selectAll = useCallback(
    () => onModelChange(null),
    [onModelChange],
  );

  const clearAll = useCallback(
    () => onModelChange([]),
    [onModelChange],
  );

  const isAllSelected = !model; // null model = all selected

  return (
    <div className="flex max-h-80 w-64 flex-col bg-white text-sm">
      <div className="border-b border-ink-200 px-2 py-1.5">
        <input
          className="w-full rounded border border-ink-200 px-2 py-1 text-xs placeholder:text-ink-400 focus:border-ink-500 focus:outline-none"
          placeholder="Search..."
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
      </div>
      <div className="flex items-center gap-2 border-b border-ink-100 px-2 py-1 text-xs">
        <button
          className="text-blue-600 hover:underline"
          onClick={isAllSelected ? clearAll : selectAll}
        >
          {isAllSelected ? "Clear all" : "Select all"}
        </button>
        <span className="ml-auto text-ink-400">
          {selected.size}/{allValues.length}
        </span>
      </div>
      <div className="flex-1 overflow-y-auto px-1 py-1">
        {visible.map(v => (
          <label
            key={v}
            className="flex cursor-pointer items-center gap-2 rounded px-2 py-0.5 hover:bg-ink-50"
          >
            <input
              type="checkbox"
              checked={selected.has(v)}
              onChange={() => toggle(v)}
              className="h-3.5 w-3.5 rounded border-ink-300"
            />
            <span className="truncate">{v}</span>
          </label>
        ))}
        {visible.length === 0 && (
          <div className="px-2 py-2 text-xs text-ink-400">No matches</div>
        )}
      </div>
    </div>
  );
}
