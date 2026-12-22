import { useEffect, useMemo, useState } from "react";
import { api } from "./api";

function parseNum(raw) {
  const n = Number(String(raw ?? "").replace(/\s+/g, "").replace(",", "."));
  return Number.isFinite(n) ? n : 0;
}

function formatGrams(value) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const rounded = Math.round(value * 10) / 10;
  return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(rounded)}\u00A0г`;
}

/**
 * Safe recursive-descent math parser (no eval).
 * Supports +, -, *, /, parentheses, numbers, and variables (С1, МУКА, ВСЕГО, ingredient names).
 */
function evaluateExpression(rawExpr, varsMap) {
  let expr = String(rawExpr ?? "").trim();
  if (expr.startsWith("=")) expr = expr.slice(1).trim();
  if (!expr) return { value: 0, error: null };

  // Replace known multi-word or Cyrillic variable names longest-first
  const keys = Object.keys(varsMap).sort((a, b) => b.length - a.length);
  let substituted = expr;
  for (const key of keys) {
    if (!key) continue;
    const escaped = key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`(?<![\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])`, "giu");
    substituted = substituted.replace(re, String(varsMap[key]));
  }

  // Normalize Russian decimal commas
  substituted = substituted.replace(/(\d),(\d)/g, "$1.$2");

  // Tokenize numbers, operators, parentheses
  const tokens = [];
  let i = 0;
  while (i < substituted.length) {
    const ch = substituted[i];
    if (/\s/.test(ch)) {
      i++;
      continue;
    }
    if ("+-*/()".includes(ch)) {
      tokens.push({ type: ch, val: ch });
      i++;
      continue;
    }
    if (/[0-9.]/.test(ch)) {
      let numStr = "";
      while (i < substituted.length && /[0-9.]/.test(substituted[i])) {
        numStr += substituted[i++];
      }
      const num = Number(numStr);
      if (!Number.isFinite(num)) {
        return { value: 0, error: `Некорректное число: ${numStr}` };
      }
      tokens.push({ type: "num", val: num });
      continue;
    }
    // Unknown identifier left over
    let ident = "";
    while (i < substituted.length && !/[\s+\-*/()]/.test(substituted[i])) {
      ident += substituted[i++];
    }
    return { value: 0, error: `Неизвестное имя: «${ident}»` };
  }

  let pos = 0;
  function peek() {
    return tokens[pos];
  }
  function consume() {
    return tokens[pos++];
  }

  function parseExpr() {
    let left = parseTerm();
    while (peek() && (peek().type === "+" || peek().type === "-")) {
      const op = consume().type;
      const right = parseTerm();
      left = op === "+" ? left + right : left - right;
    }
    return left;
  }

  function parseTerm() {
    let left = parseFactor();
    while (peek() && (peek().type === "*" || peek().type === "/")) {
      const op = consume().type;
      const right = parseFactor();
      if (op === "/") {
        if (right === 0) throw new Error("Деление на 0");
        left = left / right;
      } else {
        left = left * right;
      }
    }
    return left;
  }

  function parseFactor() {
    const tok = peek();
    if (!tok) throw new Error("Незавершённая формула");
    if (tok.type === "+" || tok.type === "-") {
      consume();
      const inner = parseFactor();
      return tok.type === "-" ? -inner : inner;
    }
    if (tok.type === "(") {
      consume();
      const val = parseExpr();
      if (!peek() || peek().type !== ")") throw new Error("Нет закрывающей скобки )");
      consume();
      return val;
    }
    if (tok.type === "num") {
      consume();
      return tok.val;
    }
    throw new Error("Ошибка синтаксиса");
  }

  try {
    const result = parseExpr();
    if (pos < tokens.length) throw new Error("Лишние символы в формуле");
    if (!Number.isFinite(result)) throw new Error("Некорректный результат");
    return { value: result, error: null };
  } catch (err) {
    return { value: 0, error: err.message };
  }
}

function evaluateIngredients(ingredients) {
  // Pass 1: compute fixed grams and flour total first so % rows can reference total flour
  const rows = ingredients.map((ing) => ({ ...ing }));
  const computed = new Array(rows.length).fill(null);

  // First pass: resolve fixed grams (and flour rows with fixed grams or formulas)
  let runningTotal = 0;
  let flourTotal = 0;
  const vars = {};

  function syncGlobalVars() {
    vars["МУКА"] = flourTotal;
    vars["MUKA"] = flourTotal;
    vars["ВСЕГО"] = runningTotal;
    vars["VSEGO"] = runningTotal;
  }

  // First pass for "grams" and "formula" rows in order, and collect flour base
  for (let idx = 0; idx < rows.length; idx++) {
    const ing = rows[idx];
    if (ing.mode === "grams") {
      const g = parseNum(ing.value);
      computed[idx] = { grams: g, error: null };
      runningTotal += g;
      if (ing.is_flour) flourTotal += g;
      const rowAlias = `С${idx + 1}`;
      vars[rowAlias] = g;
      vars[`R${idx + 1}`] = g;
      if (ing.name.trim()) vars[ing.name.trim()] = g;
    }
  }

  // Second pass: resolve "pct" (based on flourTotal) and "formula" rows sequentially
  runningTotal = 0;
  let currentFlour = 0;
  for (let idx = 0; idx < rows.length; idx++) {
    const ing = rows[idx];
    let g = 0;
    let err = null;

    if (ing.mode === "grams") {
      g = parseNum(ing.value);
    } else if (ing.mode === "pct") {
      const pct = parseNum(ing.value);
      const base = flourTotal > 0 ? flourTotal : 1000;
      g = (base * pct) / 100;
    } else if (ing.mode === "formula") {
      vars["МУКА"] = flourTotal > 0 ? flourTotal : currentFlour;
      vars["MUKA"] = vars["МУКА"];
      vars["ВСЕГО"] = runningTotal;
      vars["VSEGO"] = runningTotal;
      const res = evaluateExpression(ing.value, vars);
      g = res.value;
      err = res.error;
    }

    computed[idx] = { grams: g, error: err };
    runningTotal += g;
    if (ing.is_flour) currentFlour += g;
    vars[`С${idx + 1}`] = g;
    vars[`R${idx + 1}`] = g;
    if (ing.name.trim()) vars[ing.name.trim()] = g;
  }

  syncGlobalVars();
  const baseFlour = flourTotal > 0 ? flourTotal : currentFlour;
  return {
    rows: rows.map((ing, idx) => {
      const g = computed[idx].grams;
      const pctOfFlour = baseFlour > 0 ? (g / baseFlour) * 100 : null;
      return {
        ...ing,
        grams: g,
        pctOfFlour,
        error: computed[idx].error,
      };
    }),
    singleWeight: runningTotal,
    flourWeight: baseFlour,
  };
}

const DEFAULT_INGREDIENTS = [
  { name: "Мука 330W", mode: "grams", value: "1000", is_flour: true },
  { name: "Мука 200W", mode: "grams", value: "500", is_flour: true },
  { name: "Вода", mode: "pct", value: "70", is_flour: false },
  { name: "Закваска", mode: "pct", value: "20", is_flour: false },
  { name: "Соль", mode: "formula", value: "=МУКА * 0.02", is_flour: false },
];

export function FormulaBuilder({ canEdit }) {
  const [savedList, setSavedList] = useState([]);
  const [sheetBatches, setSheetBatches] = useState([]);
  const [assortment, setAssortment] = useState([]);
  const [activeId, setActiveId] = useState(null); // null = new/sandbox
  const [name, setName] = useState("Новый замес");
  const [singleWeightOverride, setSingleWeightOverride] = useState("");
  const [technology, setTechnology] = useState("");
  const [ingredients, setIngredients] = useState(DEFAULT_INGREDIENTS);
  const [products, setProducts] = useState([]);

  const [scaleMode, setScaleMode] = useState("batches"); // batches | weight | products
  const [batchesCount, setBatchesCount] = useState("1");
  const [targetWeight, setTargetWeight] = useState("3000");

  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api("/api/bakery/formulas").then(setSavedList).catch(() => {});
    api("/api/bakery/batches")
      .then((res) => setSheetBatches(res.batches || []))
      .catch(() => {});
    api("/api/bakery/products").then(setAssortment).catch(() => {});
  }, []);

  const evaluated = useMemo(() => evaluateIngredients(ingredients), [ingredients]);

  const effectiveSingleWeight = useMemo(() => {
    const ov = parseNum(singleWeightOverride);
    return ov > 0 ? ov : evaluated.singleWeight;
  }, [singleWeightOverride, evaluated.singleWeight]);

  const productsTotalGrams = useMemo(
    () =>
      products.reduce(
        (acc, p) => acc + parseNum(p.qty) * parseNum(p.unit_weight_grams),
        0
      ),
    [products]
  );

  const multiplier = useMemo(() => {
    if (scaleMode === "products") {
      return effectiveSingleWeight > 0 ? productsTotalGrams / effectiveSingleWeight : 0;
    }
    if (scaleMode === "weight") {
      const tw = parseNum(targetWeight);
      return effectiveSingleWeight > 0 ? tw / effectiveSingleWeight : 1;
    }
    return Math.max(0, parseNum(batchesCount));
  }, [scaleMode, batchesCount, targetWeight, productsTotalGrams, effectiveSingleWeight]);

  function loadFormula(item) {
    setActiveId(item.id);
    setName(item.name);
    setSingleWeightOverride(
      item.single_weight_override ? String(item.single_weight_override) : ""
    );
    setTechnology(item.technology || "");
    setIngredients(
      item.ingredients.length > 0
        ? item.ingredients.map((i) => ({ ...i }))
        : DEFAULT_INGREDIENTS
    );
    setProducts((item.products || []).map((p) => ({
      name: p.name,
      qty: String(p.qty ?? 0),
      unit_weight_grams: String(p.unit_weight_grams ?? 0),
    })));
    setNotice("");
    setError("");
  }

  function startNew() {
    setActiveId(null);
    setName("Новый замес");
    setSingleWeightOverride("");
    setTechnology("");
    setIngredients(DEFAULT_INGREDIENTS.map((i) => ({ ...i })));
    setProducts([]);
    setNotice("");
    setError("");
  }

  function importFromSheet(batchName) {
    const batch = sheetBatches.find((b) => b.name === batchName);
    if (!batch) return;
    setActiveId(null);
    setName(`${batch.name} (конструктор)`);
    setSingleWeightOverride(batch.single_weight ? String(batch.single_weight) : "");
    setTechnology((batch.comments || []).join("\n\n"));
    setIngredients(
      batch.ingredients.map((ing) => ({
        name: ing.name,
        mode: "grams",
        value: String(ing.single_grams ?? ing.total_grams ?? 0),
        is_flour: ing.name.toLowerCase().includes("мука"),
      }))
    );
    setProducts(
      (batch.products || []).map((p) => ({
        name: p.name,
        qty: String(p.qty ?? 0),
        unit_weight_grams: String(p.unit_weight_grams ?? 0),
      }))
    );
    setNotice(`Загружен шаблон из таблицы: ${batch.name}`);
    setError("");
  }

  function updateRow(idx, patch) {
    setIngredients((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  }

  function addRow() {
    setIngredients((prev) => [
      ...prev,
      { name: "Ингредиент", mode: "grams", value: "0", is_flour: false },
    ]);
  }

  function removeRow(idx) {
    setIngredients((prev) => prev.filter((_, i) => i !== idx));
  }

  function updateProduct(idx, patch) {
    setProducts((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const next = { ...row, ...patch };
        if (patch.name !== undefined && parseNum(next.unit_weight_grams) === 0) {
          const found = assortment.find(
            (a) => a.name.toLowerCase() === patch.name.trim().toLowerCase()
          );
          if (found?.weight_grams) {
            const parsedW = parseNum(found.weight_grams.replace(/[^\d.,]/g, ""));
            if (parsedW > 0) next.unit_weight_grams = String(parsedW);
          }
        }
        return next;
      })
    );
  }

  function addProduct() {
    setProducts((prev) => [...prev, { name: "", qty: "1", unit_weight_grams: "0" }]);
  }

  function removeProduct(idx) {
    setProducts((prev) => prev.filter((_, i) => i !== idx));
  }

  async function saveFormula(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const ov = parseNum(singleWeightOverride);
      const payload = {
        name: name.trim(),
        technology,
        single_weight_override: ov > 0 ? ov : null,
        ingredients: ingredients.map((i) => ({
          name: i.name.trim() || "Без названия",
          mode: i.mode,
          value: String(i.value ?? "0"),
          is_flour: !!i.is_flour,
        })),
        products: products
          .filter((p) => p.name.trim())
          .map((p) => ({
            name: p.name.trim(),
            qty: parseNum(p.qty),
            unit_weight_grams: parseNum(p.unit_weight_grams),
          })),
      };
      if (activeId) {
        const updated = await api(`/api/bakery/formulas/${activeId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        setSavedList((prev) =>
          prev
            .map((r) => (r.id === updated.id ? updated : r))
            .sort((a, b) => a.name.localeCompare(b.name, "ru"))
        );
        setNotice(`Сохранено: ${updated.name} — теперь отображается во вкладке «Замесы»`);
      } else {
        const created = await api("/api/bakery/formulas", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setSavedList((prev) =>
          [...prev, created].sort((a, b) => a.name.localeCompare(b.name, "ru"))
        );
        setActiveId(created.id);
        setNotice(`Создан замес: ${created.name} — теперь отображается во вкладке «Замесы»`);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function deleteFormula() {
    if (!activeId) return;
    if (!window.confirm(`Удалить рецепт «${name}»?`)) return;
    setError("");
    try {
      await api(`/api/bakery/formulas/${activeId}`, { method: "DELETE" });
      setSavedList((prev) => prev.filter((r) => r.id !== activeId));
      startNew();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="bakery-stack">
      <section className="card">
        <div className="bakery-top-row">
          <div>
            <h2>Конструктор замеса</h2>
            <div className="muted">
              Редактируйте граммы, пекарские % к муке или формулы (например,{" "}
              <code>=МУКА * 0.7</code> или <code>=(С1 + С2) * 0.02</code>)
            </div>
          </div>
          <button type="button" className="ghost" onClick={startNew}>
            + Новый
          </button>
        </div>

        {(savedList.length > 0 || sheetBatches.length > 0) && (
          <div className="builder-presets">
            {savedList.length > 0 && (
              <div className="category-chips">
                {savedList.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={activeId === item.id ? "chip active" : "chip ghost"}
                    onClick={() => loadFormula(item)}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
            )}

            {sheetBatches.length > 0 && (
              <label className="import-select-label">
                Взять за основу замес из таблицы
                <select value="" onChange={(e) => e.target.value && importFromSheet(e.target.value)}>
                  <option value="">Выберите замес для импорта...</option>
                  {sheetBatches.map((b, idx) => (
                    <option key={`${b.name}-${idx}`} value={b.name}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        )}
      </section>

      {error && <p className="error">{error}</p>}
      {notice && <p className="ok-banner">{notice}</p>}

      <form className="card builder-card" onSubmit={saveFormula}>
        <div className="builder-meta-grid">
          <label>
            Название замеса
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </label>
          <label>
            Вес 1 раскладки, г (необяз., если отличается от суммы)
            <input
              type="number"
              min="0"
              step="1"
              placeholder={String(Math.round(evaluated.singleWeight))}
              value={singleWeightOverride}
              onChange={(e) => setSingleWeightOverride(e.target.value)}
            />
          </label>
          <div className="scale-box">
            <div className="scale-tabs">
              <button
                type="button"
                className={scaleMode === "batches" ? "chip active" : "chip ghost"}
                onClick={() => setScaleMode("batches")}
              >
                По раскладкам
              </button>
              <button
                type="button"
                className={scaleMode === "weight" ? "chip active" : "chip ghost"}
                onClick={() => setScaleMode("weight")}
              >
                По весу, г
              </button>
              <button
                type="button"
                className={scaleMode === "products" ? "chip active" : "chip ghost"}
                onClick={() => setScaleMode("products")}
              >
                По изделиям
              </button>
            </div>
            {scaleMode === "batches" && (
              <input
                type="number"
                min="0"
                step="0.1"
                value={batchesCount}
                onChange={(e) => setBatchesCount(e.target.value)}
                aria-label="Количество раскладок"
              />
            )}
            {scaleMode === "weight" && (
              <input
                type="number"
                min="0"
                step="10"
                value={targetWeight}
                onChange={(e) => setTargetWeight(e.target.value)}
                aria-label="Целевой вес теста в граммах"
              />
            )}
            {scaleMode === "products" && (
              <div className="scale-products-info">
                По изделиям: <strong>{formatGrams(productsTotalGrams)}</strong>
              </div>
            )}
          </div>
        </div>

        <div className="builder-summary-strip">
          <span>
            1 раскладка: <strong>{formatGrams(effectiveSingleWeight)}</strong>
          </span>
          {parseNum(singleWeightOverride) > 0 && (
            <span>
              Сумма состава: <strong>{formatGrams(evaluated.singleWeight)}</strong>
            </span>
          )}
          <span>
            Мука (база 100%): <strong>{formatGrams(evaluated.flourWeight)}</strong>
          </span>
          <span>
            Итого на замес ({Math.round(multiplier * 100) / 100}×):{" "}
            <strong>{formatGrams(evaluated.singleWeight * multiplier)}</strong>
          </span>
        </div>

        <div className="builder-rows">
          {evaluated.rows.map((row, idx) => (
            <div className="builder-row" key={idx}>
              <div className="builder-row-top">
                <span className="builder-var">С{idx + 1}</span>
                <input
                  className="builder-name-input"
                  value={row.name}
                  onChange={(e) => updateRow(idx, { name: e.target.value })}
                  placeholder="Название ингредиента"
                />
                <label className="flour-check" title="Входит в 100% муки">
                  <input
                    type="checkbox"
                    checked={!!row.is_flour}
                    onChange={(e) => updateRow(idx, { is_flour: e.target.checked })}
                  />
                  <span>Мука</span>
                </label>
                <button
                  type="button"
                  className="bad small-btn"
                  onClick={() => removeRow(idx)}
                  aria-label="Удалить строку"
                >
                  ✕
                </button>
              </div>

              <div className="builder-row-bottom">
                <select
                  className="builder-mode-select"
                  value={row.mode}
                  onChange={(e) => updateRow(idx, { mode: e.target.value })}
                >
                  <option value="grams">г</option>
                  <option value="pct">% муки</option>
                  <option value="formula">fx формула</option>
                </select>
                <input
                  className="builder-val-input"
                  value={row.value}
                  onChange={(e) => updateRow(idx, { value: e.target.value })}
                  placeholder={
                    row.mode === "formula" ? "=МУКА * 0.7" : row.mode === "pct" ? "70" : "1000"
                  }
                />
                <div className="builder-result">
                  <strong>{formatGrams(row.grams * multiplier)}</strong>
                  <span className="muted">
                    {row.pctOfFlour !== null ? `${Math.round(row.pctOfFlour * 10) / 10}%` : ""}
                  </span>
                </div>
              </div>

              {row.error && <div className="error builder-row-err">{row.error}</div>}
            </div>
          ))}
        </div>

        <button type="button" className="ghost" onClick={addRow}>
          + Добавить ингредиент
        </button>

        <div className="builder-products-section">
          <div className="builder-products-head">
            <div>
              <strong>Изделия из ассортимента</strong>
              <div className="muted">Из каких готовых изделий складывается этот замес</div>
            </div>
            <button type="button" className="ghost small-btn" onClick={addProduct}>
              + Изделие
            </button>
          </div>

          <datalist id="assortment-list">
            {assortment.map((a) => (
              <option key={a.id} value={a.name} />
            ))}
          </datalist>

          {products.length === 0 ? (
            <p className="muted">
              Пока не выбрано ни одного изделия. Нажмите «+ Изделие» или импортируйте замес из таблицы.
            </p>
          ) : (
            <div className="builder-rows">
              {products.map((prod, pIdx) => {
                const lineGrams = parseNum(prod.qty) * parseNum(prod.unit_weight_grams);
                return (
                  <div className="builder-row" key={pIdx}>
                    <div className="builder-row-top">
                      <input
                        className="builder-name-input"
                        list="assortment-list"
                        placeholder="Выберите изделие из ассортимента..."
                        value={prod.name}
                        onChange={(e) => updateProduct(pIdx, { name: e.target.value })}
                      />
                      <button
                        type="button"
                        className="bad small-btn"
                        onClick={() => removeProduct(pIdx)}
                        aria-label="Удалить изделие"
                      >
                        ✕
                      </button>
                    </div>
                    <div className="builder-prod-bottom">
                      <label>
                        Шт
                        <input
                          type="number"
                          min="0"
                          step="1"
                          value={prod.qty}
                          onChange={(e) => updateProduct(pIdx, { qty: e.target.value })}
                        />
                      </label>
                      <label>
                        Вес 1 шт, г
                        <input
                          type="number"
                          min="0"
                          step="1"
                          value={prod.unit_weight_grams}
                          onChange={(e) =>
                            updateProduct(pIdx, { unit_weight_grams: e.target.value })
                          }
                        />
                      </label>
                      <div className="builder-result">
                        <strong>{formatGrams(lineGrams)}</strong>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {products.length > 0 && (
            <div className="prod-formula-note">
              Сумма по изделиям: <strong>{formatGrams(productsTotalGrams)}</strong>
              {effectiveSingleWeight > 0 && (
                <>
                  {" "}
                  ÷ {formatGrams(effectiveSingleWeight)} ={" "}
                  <strong>
                    {new Intl.NumberFormat("ru-RU", {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    }).format(Math.round((productsTotalGrams / effectiveSingleWeight) * 100) / 100)}{" "}
                    раскл.
                  </strong>
                </>
              )}
            </div>
          )}
        </div>

        <label>
          Технология приготовления
          <textarea
            rows={3}
            placeholder="Аутолиз, замес, время, температура..."
            value={technology}
            onChange={(e) => setTechnology(e.target.value)}
          />
        </label>

        {canEdit && (
          <div className="row">
            <button type="submit" disabled={saving}>
              {saving ? "Сохраняю..." : activeId ? "Сохранить изменения" : "Сохранить рецепт"}
            </button>
            {activeId && (
              <button type="button" className="bad" onClick={deleteFormula}>
                Удалить
              </button>
            )}
          </div>
        )}
      </form>
    </div>
  );
}
