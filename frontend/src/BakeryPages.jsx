import { useEffect, useMemo, useState } from "react";
import { api, getToken } from "./api";

function formatDateTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatGrams(value) {
  if (value === null || value === undefined) return "—";
  const rounded = Math.round(value * 10) / 10;
  return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(rounded)}\u00A0г`;
}

const PORTION_OPTIONS = [
  { key: "total", label: "Весь план" },
  { key: "half", label: "1/2" },
  { key: "third", label: "1/3" },
  { key: "single", label: "1 раскладка" },
  { key: "products", label: "Изделия" },
];

function formatQty(value) {
  const rounded = Math.round((value || 0) * 10) / 10;
  return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(rounded);
}

function formatBatchesCount(value) {
  const rounded = Math.round((value || 0) * 100) / 100;
  return new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(rounded);
}

function getBatchWeight(batch, portion) {
  if (portion === "total" || portion === "products") return batch.total_weight;
  if (portion === "half") {
    if (batch.half_weight !== null && batch.half_weight !== undefined) return batch.half_weight;
    return batch.total_weight ? batch.total_weight / 2 : null;
  }
  if (portion === "third") {
    if (batch.third_weight !== null && batch.third_weight !== undefined) return batch.third_weight;
    return batch.total_weight ? batch.total_weight / 3 : null;
  }
  return batch.single_weight;
}

function getIngredientGrams(ing, portion) {
  if (portion === "total") return ing.total_grams;
  if (portion === "half") {
    if (ing.half_grams !== null && ing.half_grams !== undefined) return ing.half_grams;
    return ing.total_grams ? ing.total_grams / 2 : null;
  }
  if (portion === "third") {
    if (ing.third_grams !== null && ing.third_grams !== undefined) return ing.third_grams;
    return ing.total_grams ? ing.total_grams / 3 : null;
  }
  return ing.single_grams;
}

export function BakeryBatches() {
  const [plan, setPlan] = useState(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [includeOlder, setIncludeOlder] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [onlyActive, setOnlyActive] = useState(true);
  const [openIds, setOpenIds] = useState({});
  const [portions, setPortions] = useState({});
  const [customCounts, setCustomCounts] = useState({});

  async function load(refresh = false, targetDate = selectedDate, older = includeOlder) {
    setError("");
    if (refresh) setRefreshing(true);
    else if (!plan) setLoading(true);
    try {
      const params = new URLSearchParams({
        refresh: String(refresh),
        include_older: String(older),
      });
      if (targetDate) params.set("plan_date", targetDate);
      const data = await api(`/api/bakery/batches?${params.toString()}`);
      setPlan(data);
      if (data.selected_date && !targetDate) {
        setSelectedDate(data.selected_date);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    load(false, "", false);
  }, []);

  function pickDate(dateStr) {
    setSelectedDate(dateStr);
    load(false, dateStr, includeOlder);
  }

  function toggleOlderDates() {
    const next = !includeOlder;
    setIncludeOlder(next);
    load(false, selectedDate, next);
  }

  const filteredBatches = useMemo(() => {
    const list = plan?.batches || [];
    const q = query.trim().toLowerCase();
    return list.filter((batch) => {
      if (onlyActive && (!batch.total_weight || batch.total_weight <= 0)) {
        return false;
      }
      if (!q) return true;
      if (batch.name.toLowerCase().includes(q)) return true;
      return batch.ingredients.some((ing) => ing.name.toLowerCase().includes(q));
    });
  }, [plan, query, onlyActive]);

  function toggleBatch(key) {
    setOpenIds((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function setBatchPortion(key, portion) {
    setPortions((prev) => ({ ...prev, [key]: portion }));
  }

  return (
    <div className="bakery-stack">
      <section className="card bakery-header-card">
        <div className="bakery-top-row">
          <div>
            <h2>План замесов</h2>
            <div className="muted">
              {plan?.selected_date
                ? `На день: ${plan.selected_date}${plan.orders_source === "sql" ? " (из БД orders)" : plan.default_date && plan.selected_date !== plan.default_date ? " (прогноз по таблице)" : " (основной план)"}`
                : plan?.date
                  ? `Дата таблицы: ${plan.date}`
                  : "Данные из Google Таблицы"}
            </div>
            {plan?.fetched_at && (
              <div className="updated-meta">
                Обновлено: {formatDateTime(plan.fetched_at)}
                {plan.orders_updated_at && (
                  <> · Заказ в БД: {formatDateTime(plan.orders_updated_at)}</>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            className="refresh-btn"
            onClick={() => load(true, selectedDate)}
            disabled={refreshing}
          >
            {refreshing ? "Обновляю..." : "Обновить"}
          </button>
        </div>

        {(plan?.available_dates?.length > 0 || plan?.has_older_dates || includeOlder) && (
          <div className="date-strip" role="group" aria-label="Выбор даты">
            {(plan?.available_dates || []).map((d) => {
              const isCurrent = (plan.selected_date || selectedDate) === d;
              const isDefault = plan.default_date === d;
              return (
                <button
                  key={d}
                  type="button"
                  className={isCurrent ? "date-chip active" : "date-chip ghost"}
                  onClick={() => pickDate(d)}
                >
                  {d}
                  {isDefault ? " ★" : ""}
                </button>
              );
            })}
            {(plan?.has_older_dates || includeOlder) && (
              <button
                type="button"
                className="date-chip ghost"
                onClick={toggleOlderDates}
              >
                {includeOlder ? "Скрыть старше недели" : "+ Старше недели"}
              </button>
            )}
          </div>
        )}

        {plan?.flour_stock?.length > 0 && (
          <div className="flour-chips">
            {plan.flour_stock.map((item) => (
              <div className="flour-chip" key={item.name}>
                <span className="muted">{item.name}</span>
                <strong>{formatGrams(item.grams)}</strong>
              </div>
            ))}
          </div>
        )}

        <div className="bakery-filters">
          <input
            type="search"
            placeholder="Поиск теста или ингредиента..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button
            type="button"
            className={onlyActive ? "filter-toggle active" : "filter-toggle ghost"}
            onClick={() => setOnlyActive((prev) => !prev)}
          >
            {onlyActive ? "Показаны: на смену (> 0)" : "Показаны: все рецепты"}
          </button>
        </div>
      </section>

      {error && <p className="error">{error}</p>}
      {loading && <section className="card muted">Загружаю замесы из таблицы...</section>}

      {!loading && filteredBatches.length === 0 && (
        <section className="card muted">
          Ничего не найдено. Попробуй сбросить поиск или включить все рецепты.
        </section>
      )}

      {filteredBatches.map((batch, idx) => {
        const key = `${batch.number ?? "x"}-${batch.name}-${idx}`;
        const isOpen = !!openIds[key];
        const hasCustomCount = customCounts[key] !== undefined && customCounts[key] !== "";
        const effectiveCount = hasCustomCount
          ? Number(String(customCounts[key]).replace(",", ".")) || 0
          : batch.batches_count;
        const effectiveBatch = hasCustomCount && batch.single_weight
          ? {
              ...batch,
              batches_count: effectiveCount,
              total_weight: batch.single_weight * effectiveCount,
              half_weight: (batch.single_weight * effectiveCount) / 2,
              third_weight: (batch.single_weight * effectiveCount) / 3,
              ingredients: batch.ingredients.map((ing) => {
                const s = ing.single_grams ?? 0;
                const tot = s * effectiveCount;
                return {
                  ...ing,
                  total_grams: tot,
                  half_grams: tot / 2,
                  third_grams: tot / 3,
                };
              }),
            }
          : batch;
        const isEmptyBatch =
          !effectiveBatch.batches_count ||
          effectiveBatch.batches_count <= 0 ||
          !effectiveBatch.total_weight ||
          effectiveBatch.total_weight <= 0;
        const portion = portions[key] || (effectiveBatch.total_weight > 0 ? "total" : "single");
        const activeWeight = getBatchWeight(effectiveBatch, portion);

        return (
          <article className={`card batch-card ${isEmptyBatch ? "batch-empty" : ""}`} key={key}>
            <button
              type="button"
              className="batch-summary"
              onClick={() => toggleBatch(key)}
              aria-expanded={isOpen}
            >
              <div className="batch-title-wrap">
                {batch.number !== null && batch.number !== undefined ? (
                  <span className="batch-num">{batch.number}</span>
                ) : batch.is_custom ? (
                  <span className="batch-num batch-custom-tag" title="Создано в Конструкторе">fx</span>
                ) : null}
                <div>
                  <div className="batch-name">{batch.name}</div>
                  <div className="batch-meta">
                    {effectiveBatch.batches_count !== null && effectiveBatch.batches_count !== undefined
                      ? `Раскладок: ${formatBatchesCount(effectiveBatch.batches_count)}`
                      : "Справочный рецепт"}
                    {effectiveBatch.single_weight ? ` · 1 раскл: ${formatGrams(effectiveBatch.single_weight)}` : ""}
                  </div>
                </div>
              </div>
              <div className="batch-right">
                <div className="batch-weight">{formatGrams(activeWeight)}</div>
                <span className="batch-chevron">{isOpen ? "▲" : "▼"}</span>
              </div>
            </button>

            {isOpen && (
              <div className="batch-body">
                <div className="portion-bar" role="group" aria-label="Выбор порции">
                  {PORTION_OPTIONS.map((opt) => (
                    <button
                      key={opt.key}
                      type="button"
                      className={portion === opt.key ? "portion-btn active" : "portion-btn ghost"}
                      onClick={() => setBatchPortion(key, opt.key)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                {portion !== "products" && effectiveBatch.single_weight > 0 && (
                  <div className="custom-scale-row">
                    <label className="custom-scale-label">
                      <span>Раскладок:</span>
                      <input
                        type="number"
                        min="0"
                        step="0.1"
                        value={
                          customCounts[key] !== undefined
                            ? customCounts[key]
                            : String(batch.batches_count ?? 1)
                        }
                        onChange={(e) =>
                          setCustomCounts((prev) => ({ ...prev, [key]: e.target.value }))
                        }
                      />
                    </label>
                    {hasCustomCount && (
                      <button
                        type="button"
                        className="ghost small-btn"
                        onClick={() =>
                          setCustomCounts((prev) => {
                            const next = { ...prev };
                            delete next[key];
                            return next;
                          })
                        }
                      >
                        Сброс
                      </button>
                    )}
                  </div>
                )}

                {portion === "products" ? (
                  <div className="batch-products-box">
                    {(effectiveBatch.products || []).length === 0 ? (
                      <p className="muted">Список изделий для этого замеса не найден в листе «2. Пекарня».</p>
                    ) : (
                      <>
                        <div className="ingredient-list">
                          {(effectiveBatch.products || [])
                            .slice()
                            .sort((a, b) => (b.qty || 0) - (a.qty || 0))
                            .map((prod, pIdx) => (
                              <div
                                className={`ingredient-row ${prod.qty > 0 ? "" : "prod-zero"}`}
                                key={`${prod.name}-${pIdx}`}
                              >
                                <span className="ingredient-name">
                                  <span>{prod.name}</span>
                                  {prod.unit_weight_grams ? (
                                    <span className="ingredient-pct">
                                      по {formatGrams(prod.unit_weight_grams)}
                                    </span>
                                  ) : null}
                                </span>
                                <span className="ingredient-val prod-right">
                                  <span className="prod-qty">{formatQty(prod.qty)}&nbsp;шт</span>
                                  {prod.total_grams !== null && prod.total_grams !== undefined && (
                                    <span>· {formatGrams(prod.total_grams)}</span>
                                  )}
                                </span>
                              </div>
                            ))}
                        </div>
                        {effectiveBatch.single_weight > 0 && (
                          <div className="prod-formula-note">
                            Сумма по изделиям:{" "}
                            <strong>
                              {formatGrams(
                                (effectiveBatch.products || []).reduce((acc, p) => acc + (p.total_grams || 0), 0)
                              )}
                            </strong>
                            {effectiveBatch.batches_count !== null && effectiveBatch.batches_count !== undefined && (
                              <>
                                {" "}
                                ÷ {formatGrams(effectiveBatch.single_weight)} ={" "}
                                <strong>{formatBatchesCount(effectiveBatch.batches_count)} раскл.</strong>
                              </>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                ) : (
                  <div className="ingredient-list">
                    {effectiveBatch.ingredients.map((ing, iIdx) => (
                      <div className="ingredient-row" key={`${ing.name}-${iIdx}`}>
                        <span className="ingredient-name">
                          {ing.name}
                          {ing.percent && <span className="ingredient-pct">{ing.percent}</span>}
                        </span>
                        <span className="ingredient-val">
                          {formatGrams(getIngredientGrams(ing, portion))}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                {batch.comments.length > 0 && (
                  <div className="tech-box">
                    <div className="tech-title">Технология приготовления</div>
                    {batch.comments.map((comment, cIdx) => (
                      <p className="tech-step" key={cIdx}>
                        {comment}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            )}
          </article>
        );
      })}
    </div>
  );
}

const PRODUCT_CATEGORIES = ["Выпечка", "Кондитерка", "Полуфабрикаты"];

const EMPTY_PRODUCT = {
  name: "",
  category: "Выпечка",
  weight_grams: "",
  description: "",
  baking_notes: "",
  image_url: "",
};

export function BakeryProducts({ canEdit }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("Все");
  const [selected, setSelected] = useState(null);
  const [editing, setEditing] = useState(null); // null | "new" | product object
  const [form, setForm] = useState(EMPTY_PRODUCT);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);

  async function load() {
    setLoading(true);
    setError("");
    try {
      setItems(await api("/api/bakery/products"));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const categories = useMemo(() => {
    const set = new Set(PRODUCT_CATEGORIES);
    items.forEach((item) => {
      if (item.category) set.add(item.category);
    });
    return ["Все", ...Array.from(set)];
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      if (categoryFilter !== "Все" && item.category !== categoryFilter) return false;
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        item.baking_notes.toLowerCase().includes(q)
      );
    });
  }, [items, query, categoryFilter]);

  function startCreate() {
    setEditing("new");
    setForm(EMPTY_PRODUCT);
    setNotice("");
    setError("");
  }

  function startEdit(item) {
    setEditing(item);
    setForm({
      name: item.name,
      category: item.category || "",
      weight_grams: item.weight_grams || "",
      description: item.description || "",
      baking_notes: item.baking_notes || "",
      image_url: item.image_url || "",
    });
    setNotice("");
    setError("");
  }

  async function uploadPhoto(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError("");
    try {
      const headers = { "Content-Type": file.type || "application/octet-stream" };
      const token = getToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch("/api/bakery/products/upload", {
        method: "POST",
        headers,
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Не удалось загрузить фото");
      setForm((p) => ({ ...p, image_url: data.url }));
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  }

  async function saveForm(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      if (editing === "new") {
        const created = await api("/api/bakery/products", {
          method: "POST",
          body: JSON.stringify(form),
        });
        setItems((prev) => [...prev, created].sort((a, b) => a.name.localeCompare(b.name, "ru")));
        setNotice(`Добавлено: ${created.name}`);
      } else {
        const updated = await api(`/api/bakery/products/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(form),
        });
        setItems((prev) =>
          prev
            .map((row) => (row.id === updated.id ? updated : row))
            .sort((a, b) => a.name.localeCompare(b.name, "ru"))
        );
        if (selected?.id === updated.id) setSelected(updated);
        setNotice(`Сохранено: ${updated.name}`);
      }
      setEditing(null);
      setForm(EMPTY_PRODUCT);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function removeItem(item) {
    if (!window.confirm(`Удалить «${item.name}»?`)) return;
    setError("");
    try {
      await api(`/api/bakery/products/${item.id}`, { method: "DELETE" });
      setItems((prev) => prev.filter((row) => row.id !== item.id));
      if (selected?.id === item.id) setSelected(null);
    } catch (err) {
      setError(err.message);
    }
  }

  async function syncAssortment() {
    setError("");
    setNotice("");
    try {
      const res = await api("/api/bakery/products/sync", { method: "POST" });
      setNotice(`Подтянуто новых позиций из Ассортимента: ${res.added}`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  const editForm = editing && (
    <form className="card product-form" onSubmit={saveForm}>
      <h3>{editing === "new" ? "Новое изделие" : `Редактирование: ${editing.name}`}</h3>
      <label>
        Название
        <input
          value={form.name}
          onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
          required
        />
      </label>
      <div className="form-two-col">
        <label>
          Категория
          <select
            value={form.category}
            onChange={(e) => setForm((p) => ({ ...p, category: e.target.value }))}
          >
            <option value="">Без категории</option>
            {PRODUCT_CATEGORIES.map((cat) => (
              <option key={cat} value={cat}>{cat}</option>
            ))}
          </select>
        </label>
        <label>
          Вес / выход
          <input
            placeholder="например, 600 г"
            value={form.weight_grams}
            onChange={(e) => setForm((p) => ({ ...p, weight_grams: e.target.value }))}
          />
        </label>
      </div>
      <div className="photo-field">
        <span>Фото готового изделия</span>
        <div className="photo-controls">
          <label className="upload-btn">
            {uploading ? "Загружаю..." : "Загрузить фото"}
            <input
              type="file"
              accept="image/*"
              onChange={uploadPhoto}
              disabled={uploading}
              hidden
            />
          </label>
          <input
            type="url"
            placeholder="или вставьте ссылку на фото..."
            value={form.image_url}
            onChange={(e) => setForm((p) => ({ ...p, image_url: e.target.value }))}
          />
        </div>
        {form.image_url && (
          <div className="photo-preview-wrap">
            <img className="photo-preview" src={form.image_url} alt="Превью изделия" />
            <button
              type="button"
              className="ghost small-btn"
              onClick={() => setForm((p) => ({ ...p, image_url: "" }))}
            >
              Убрать фото
            </button>
          </div>
        )}
      </div>
      <label>
        Описание изделия
        <textarea
          rows={3}
          placeholder="Внешний вид, вкус, начинка, посыпка..."
          value={form.description}
          onChange={(e) => setForm((p) => ({ ...p, description: e.target.value }))}
        />
      </label>
      <label>
        Технологические заметки (как должно быть приготовлено)
        <textarea
          rows={3}
          placeholder="Формовка, расстойка, температура, время, пар..."
          value={form.baking_notes}
          onChange={(e) => setForm((p) => ({ ...p, baking_notes: e.target.value }))}
        />
      </label>
      <div className="row">
        <button type="submit" disabled={saving || uploading}>
          {saving ? "Сохраняю..." : "Сохранить"}
        </button>
        <button type="button" className="ghost" onClick={() => setEditing(null)}>
          Отмена
        </button>
      </div>
    </form>
  );

  if (selected) {
    return (
      <div className="bakery-stack">
        <div className="detail-topbar">
          <button
            type="button"
            className="ghost back-btn"
            onClick={() => {
              setSelected(null);
              setEditing(null);
            }}
          >
            ← Все изделия
          </button>
          {canEdit && (
            <div className="product-card-btns">
              <button type="button" className="ghost small-btn" onClick={() => startEdit(selected)}>
                Изм.
              </button>
              <button type="button" className="bad small-btn" onClick={() => removeItem(selected)}>
                Удал.
              </button>
            </div>
          )}
        </div>

        {error && <p className="error">{error}</p>}
        {notice && <p className="ok-banner">{notice}</p>}
        {editForm}

        <article className="card product-detail-card">
          {selected.image_url ? (
            <img
              className="product-hero-img"
              src={selected.image_url}
              alt={selected.name}
            />
          ) : (
            <div className="product-hero-placeholder">
              Фото готового изделия пока не добавлено
            </div>
          )}

          <div className="product-detail-body">
            <h2 className="product-detail-title">{selected.name}</h2>
            {(selected.category || selected.weight_grams) && (
              <div className="product-badges">
                {selected.category && <span className="pill">{selected.category}</span>}
                {selected.weight_grams && <span className="pill muted-pill">{selected.weight_grams}</span>}
              </div>
            )}

            <div className="detail-section">
              <div className="detail-label">Описание</div>
              {selected.description ? (
                <p className="product-text">{selected.description}</p>
              ) : (
                <p className="muted">Описание пока не заполнено.</p>
              )}
            </div>

            {selected.baking_notes && (
              <div className="tech-box">
                <div className="tech-title">Как должно быть приготовлено</div>
                <p className="tech-step">{selected.baking_notes}</p>
              </div>
            )}
          </div>
        </article>
      </div>
    );
  }

  return (
    <div className="bakery-stack">
      <section className="card">
        <div className="bakery-top-row">
          <div>
            <h2>Описание изделий</h2>
            <div className="muted">Нажмите на изделие, чтобы открыть карточку с фото и описанием</div>
          </div>
          {canEdit && (
            <div className="product-actions">
              <button type="button" onClick={startCreate}>+ Добавить</button>
              <button type="button" className="ghost" onClick={syncAssortment}>
                Из таблицы
              </button>
            </div>
          )}
        </div>

        <div className="bakery-filters">
          <input
            type="search"
            placeholder="Поиск изделия..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="category-chips">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                className={categoryFilter === cat ? "chip active" : "chip ghost"}
                onClick={() => setCategoryFilter(cat)}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>
      </section>

      {error && <p className="error">{error}</p>}
      {notice && <p className="ok-banner">{notice}</p>}
      {editForm}

      {loading && <section className="card muted">Загружаю изделия...</section>}

      {!loading && filtered.length === 0 && (
        <section className="card muted">Изделий пока нет или ничего не найдено.</section>
      )}

      <div className="product-grid">
        {filtered.map((item) => (
          <article className="card product-card product-card-clickable" key={item.id}>
            <button
              type="button"
              className="product-open-btn"
              onClick={() => {
                setSelected(item);
                setEditing(null);
              }}
            >
              {item.image_url && (
                <img className="product-thumb" src={item.image_url} alt="" />
              )}
              <div className="product-open-info">
                <h3 className="product-title">{item.name}</h3>
                <div className="product-badges">
                  {item.category && <span className="pill">{item.category}</span>}
                  {item.weight_grams && <span className="pill muted-pill">{item.weight_grams}</span>}
                </div>
                {item.description ? (
                  <p className="product-snippet">{item.description}</p>
                ) : (
                  <p className="muted product-empty">Открыть карточку ›</p>
                )}
              </div>
              <span className="product-arrow">›</span>
            </button>
          </article>
        ))}
      </div>
    </div>
  );
}

export function BakeryOrders() {
  const [data, setData] = useState(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [includeOlder, setIncludeOlder] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [viewMode, setViewMode] = useState("shops"); // shops | summary
  const [openShops, setOpenShops] = useState({});

  async function load(targetDate = selectedDate, older = includeOlder) {
    setError("");
    if (!data) setLoading(true);
    try {
      const params = new URLSearchParams({ include_older: String(older) });
      if (targetDate) params.set("plan_date", targetDate);
      const res = await api(`/api/bakery/orders?${params.toString()}`);
      setData(res);
      if (res.selected_date && !targetDate) {
        setSelectedDate(res.selected_date);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load("", false);
  }, []);

  function pickDate(d) {
    setSelectedDate(d);
    load(d, includeOlder);
  }

  function toggleOlder() {
    const next = !includeOlder;
    setIncludeOlder(next);
    load(selectedDate, next);
  }

  const filteredShops = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = data?.shops || [];
    if (!q) return list;
    return list
      .map((shop) => {
        if (shop.shop_name.toLowerCase().includes(q)) return shop;
        const matched = shop.items.filter((i) => i.product_name.toLowerCase().includes(q));
        if (!matched.length) return null;
        return {
          ...shop,
          items: matched,
          total_count: matched.reduce((a, b) => a + b.count, 0),
        };
      })
      .filter(Boolean);
  }, [data, query]);

  const filteredSummary = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = data?.summary || [];
    if (!q) return list;
    return list.filter((i) => i.product_name.toLowerCase().includes(q));
  }, [data, query]);

  return (
    <div className="bakery-stack">
      <section className="card">
        <div className="bakery-top-row">
          <div>
            <h2>Заказы по точкам</h2>
            <div className="muted">
              {data?.selected_date ? `На день: ${data.selected_date}` : "Загрузка..."}
            </div>
            {data?.updated_at && (
              <div className="updated-meta">
                Обновлено в БД: {formatDateTime(data.updated_at)}
              </div>
            )}
          </div>
          <button type="button" className="refresh-btn" onClick={() => load(selectedDate, includeOlder)}>
            Обновить
          </button>
        </div>

        {(data?.available_dates?.length > 0 || data?.has_older_dates || includeOlder) && (
          <div className="date-strip" role="group" aria-label="Выбор даты заказов">
            {(data?.available_dates || []).map((d) => (
              <button
                key={d}
                type="button"
                className={(data.selected_date || selectedDate) === d ? "date-chip active" : "date-chip ghost"}
                onClick={() => pickDate(d)}
              >
                {d}
              </button>
            ))}
            {(data?.has_older_dates || includeOlder) && (
              <button type="button" className="date-chip ghost" onClick={toggleOlder}>
                {includeOlder ? "Скрыть старше недели" : "+ Старше недели"}
              </button>
            )}
          </div>
        )}

        <div className="bakery-filters">
          <input
            type="search"
            placeholder="Поиск точки или изделия..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="category-chips">
            <button
              type="button"
              className={viewMode === "shops" ? "chip active" : "chip ghost"}
              onClick={() => setViewMode("shops")}
            >
              По точкам ({filteredShops.length})
            </button>
            <button
              type="button"
              className={viewMode === "summary" ? "chip active" : "chip ghost"}
              onClick={() => setViewMode("summary")}
            >
              Общая сводка ({filteredSummary.length})
            </button>
          </div>
        </div>
      </section>

      {error && <p className="error">{error}</p>}
      {loading && <section className="card muted">Загружаю заказы из БД...</section>}

      {!loading && viewMode === "shops" && (
        <>
          {filteredShops.length === 0 && (
            <section className="card muted">Заказов на выбранный день нет.</section>
          )}
          {filteredShops.map((shop) => {
            const isOpen = openShops[shop.shop_name] ?? true;
            return (
              <article className="card batch-card" key={shop.shop_name}>
                <button
                  type="button"
                  className="batch-summary"
                  onClick={() =>
                    setOpenShops((prev) => ({ ...prev, [shop.shop_name]: !isOpen }))
                  }
                >
                  <div className="batch-title-wrap">
                    <div>
                      <div className="batch-name">{shop.shop_name}</div>
                      <div className="batch-meta">Позиций: {shop.items.length}</div>
                    </div>
                  </div>
                  <div className="batch-right">
                    <span className="prod-qty">{shop.total_count} шт</span>
                    <span className="batch-chevron">{isOpen ? "▲" : "▼"}</span>
                  </div>
                </button>
                {isOpen && (
                  <div className="batch-body">
                    <div className="ingredient-list">
                      {shop.items.map((item) => (
                        <div className="ingredient-row" key={item.product_name}>
                          <span className="ingredient-name">{item.product_name}</span>
                          <span className="ingredient-val">
                            <span className="prod-qty">{item.count}&nbsp;шт</span>
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </>
      )}

      {!loading && viewMode === "summary" && (
        <section className="card">
          {filteredSummary.length === 0 ? (
            <p className="muted">Заказов на выбранный день нет.</p>
          ) : (
            <div className="ingredient-list">
              {filteredSummary.map((item) => (
                <div className="ingredient-row" key={item.product_name}>
                  <span className="ingredient-name">{item.product_name}</span>
                  <span className="ingredient-val">
                    <span className="prod-qty">{item.count}&nbsp;шт</span>
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
