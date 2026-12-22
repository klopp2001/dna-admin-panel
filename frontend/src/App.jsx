import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api";
import { BakeryBatches, BakeryOrders, BakeryProducts } from "./BakeryPages";
import { FormulaBuilder } from "./FormulaBuilder";

const ROLE_LABEL = {
  owner: "владелец",
  admin: "админ",
  baker: "пекарь",
};

const POINT_LABEL = {
  цех: "Цех",
  китчен: "Китчен",
  спиридоновка: "Спиридоновка",
};

function money(value) {
  return new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value || 0);
}

function monthRange(date = new Date()) {
  const start = new Date(date.getFullYear(), date.getMonth(), 1);
  const end = new Date(date.getFullYear(), date.getMonth() + 1, 0);
  const iso = (value) => {
    const month = String(value.getMonth() + 1).padStart(2, "0");
    const day = String(value.getDate()).padStart(2, "0");
    return `${value.getFullYear()}-${month}-${day}`;
  };
  return { from: iso(start), to: iso(end) };
}

export default function App() {
  const [admin, setAdmin] = useState(null);
  const [ready, setReady] = useState(false);
  const [screen, setScreen] = useState("login");
  const [tgUser, setTgUser] = useState(null);
  const [tgInitData, setTgInitData] = useState("");
  const [tgLinking, setTgLinking] = useState(false);

  useEffect(() => {
    const tg = window.Telegram?.WebApp;
    if (tg) {
      tg.ready();
      tg.expand();
      if (tg.initData) {
        setTgInitData(tg.initData);
      }
    }

    if (getToken()) {
      api("/api/auth/me")
        .then(setAdmin)
        .catch(() => {
          setToken(null);
          if (tg?.initData) {
            return tryTelegramAuth(tg.initData);
          }
        })
        .finally(() => setReady(true));
      return;
    }

    if (tg?.initData) {
      tryTelegramAuth(tg.initData).finally(() => setReady(true));
    } else {
      setReady(true);
    }
  }, []);

  async function tryTelegramAuth(initData) {
    try {
      const res = await api("/api/auth/telegram", {
        method: "POST",
        body: JSON.stringify({ init_data: initData }),
      });
      if (res.status === "ok" && res.token && res.admin) {
        setToken(res.token);
        setAdmin(res.admin);
      } else if (res.status === "need_register") {
        setTgUser(res.telegram_user);
        setScreen("tg_register");
      }
    } catch {
      // Fall back to regular login screen
    }
  }

  async function linkTelegram() {
    if (!tgInitData) return;
    setTgLinking(true);
    try {
      const updated = await api("/api/auth/link-telegram", {
        method: "POST",
        body: JSON.stringify({ init_data: tgInitData }),
      });
      setAdmin(updated);
    } catch (err) {
      alert(err.message);
    } finally {
      setTgLinking(false);
    }
  }

  function logout() {
    setToken(null);
    setAdmin(null);
    setScreen("login");
  }

  if (!ready) return null;

  if (!admin) {
    if (screen === "tg_register" && tgUser && tgInitData) {
      return (
        <TelegramRegister
          tgUser={tgUser}
          initData={tgInitData}
          onSuccess={(tok, adm) => {
            setToken(tok);
            setAdmin(adm);
          }}
          onLogin={() => setScreen("login")}
        />
      );
    }
    return screen === "register" ? (
      <Register onDone={() => setScreen("login")} onLogin={() => setScreen("login")} />
    ) : (
      <Login
        onSuccess={setAdmin}
        onRegister={() => setScreen("register")}
      />
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <div className="brand">Админ-панель</div>
          <div className="who">
            {admin.full_name} · {ROLE_LABEL[admin.role] || admin.role}
          </div>
        </div>
        <div className="row">
          {tgInitData && !admin.telegram_id && (
            <button className="ghost" onClick={linkTelegram} disabled={tgLinking}>
              {tgLinking ? "..." : "Привязать TG"}
            </button>
          )}
          <button className="ghost" onClick={logout}>Выйти</button>
        </div>
      </header>
      {admin.status !== "approved" ? (
        <Pending status={admin.status} />
      ) : (
        <Workspace admin={admin} />
      )}
    </div>
  );
}

function TelegramRegister({ tgUser, initData, onSuccess, onLogin }) {
  const [role, setRole] = useState("baker");
  const [shop, setShop] = useState("ЦЕХ + КИТЧЕН");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  const displayName = [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") || tgUser.username || "Сотрудник";

  async function submit(event) {
    event.preventDefault();
    setSending(true);
    setError("");
    try {
      const res = await api("/api/auth/telegram", {
        method: "POST",
        body: JSON.stringify({ init_data: initData, role, shop }),
      });
      if (res.token && res.admin) {
        onSuccess(res.token, res.admin);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="card auth" onSubmit={submit}>
      <h1>Привет, {displayName}!</h1>
      <p>Вход через Telegram без пароля. Выберите своё направление:</p>
      <label>
        Направление
        <select value={role} onChange={(e) => setRole(e.target.value)} required>
          <option value="baker">Пекарь</option>
          <option value="admin">Администратор</option>
        </select>
      </label>
      {role === "admin" && (
        <label>
          Точка
          <select value={shop} onChange={(e) => setShop(e.target.value)} required>
            <option value="ЦЕХ + КИТЧЕН">ЦЕХ + КИТЧЕН</option>
            <option value="СПИРИДОНОВКА">СПИРИДОНОВКА</option>
          </select>
        </label>
      )}
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={sending}>
        {sending ? "Отправка..." : "Запросить доступ"}
      </button>
      <button type="button" className="ghost" onClick={onLogin}>Войти по логину</button>
    </form>
  );
}


function Login({ onSuccess, onRegister }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    setError("");
    try {
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ login, password }),
      });
      setToken(data.token);
      onSuccess(data.admin);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <form className="card auth" onSubmit={submit}>
      <h1>Вход</h1>
      <p className="muted">Для верифицированных сотрудников.</p>
      <label>
        Логин
        <input value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="username" />
      </label>
      <label>
        Пароль
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
      </label>
      {error && <p className="error">{error}</p>}
      <button type="submit">Войти</button>
      <button type="button" className="ghost" onClick={onRegister}>Регистрация</button>
    </form>
  );
}

function Register({ onDone, onLogin }) {
  const [form, setForm] = useState({
    full_name: "",
    login: "",
    password: "",
    role: "baker",
    shop: "ЦЕХ + КИТЧЕН",
  });
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  function setField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  async function submit(event) {
    event.preventDefault();
    setError("");
    try {
      await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setDone(true);
    } catch (err) {
      setError(err.message);
    }
  }

  if (done) {
    return (
      <div className="card auth">
        <h1>Заявка отправлена</h1>
        <p>Профиль появится в панели после верификации владельцем.</p>
        <button onClick={onDone}>К входу</button>
      </div>
    );
  }

  return (
    <form className="card auth" onSubmit={submit}>
      <h1>Регистрация</h1>
      <label>
        Имя
        <input value={form.full_name} onChange={(e) => setField("full_name", e.target.value)} required />
      </label>
      <label>
        Логин
        <input value={form.login} onChange={(e) => setField("login", e.target.value)} required />
      </label>
      <label>
        Пароль
        <input type="password" value={form.password} onChange={(e) => setField("password", e.target.value)} required />
      </label>
      <label>
        Направление
        <select value={form.role} onChange={(e) => setField("role", e.target.value)} required>
          <option value="baker">Пекарь</option>
          <option value="admin">Администратор</option>
        </select>
      </label>
      {form.role === "admin" && (
        <label>
          Точка
          <select value={form.shop} onChange={(e) => setField("shop", e.target.value)} required>
            <option value="ЦЕХ + КИТЧЕН">ЦЕХ + КИТЧЕН</option>
            <option value="СПИРИДОНОВКА">СПИРИДОНОВКА</option>
          </select>
        </label>
      )}
      {error && <p className="error">{error}</p>}
      <button type="submit">Отправить на верификацию</button>
      <button type="button" className="ghost" onClick={onLogin}>Уже есть доступ</button>
    </form>
  );
}

function Pending({ status }) {
  return (
    <div className="page">
      <section className="card">
        <h1>Профиль не активен</h1>
        <p>
          {status === "rejected"
            ? "Владелец отклонил заявку."
            : "Ожидайте верификацию от админа."}
        </p>
      </section>
    </div>
  );
}

function Workspace({ admin }) {
  const isBaker = admin.role === "baker";
  const isManager = admin.role === "admin" || admin.role === "owner";
  const [tab, setTab] = useState(isBaker ? "batches" : "payroll");

  return (
    <div className="page">
      <nav className="tabs" aria-label="Разделы">
        {isManager && (
          <>
            <button className={tab === "payroll" ? "active" : "ghost"} onClick={() => setTab("payroll")}>Зарплата</button>
            <button className={tab === "rates" ? "active" : "ghost"} onClick={() => setTab("rates")}>Ставки</button>
          </>
        )}
        <button className={tab === "batches" ? "active" : "ghost"} onClick={() => setTab("batches")}>Замесы</button>
        <button className={tab === "orders" ? "active" : "ghost"} onClick={() => setTab("orders")}>Заказы</button>
        <button className={tab === "products" ? "active" : "ghost"} onClick={() => setTab("products")}>Изделия</button>
        <button className={tab === "builder" ? "active" : "ghost"} onClick={() => setTab("builder")}>Конструктор</button>
        {admin.role === "owner" && (
          <button className={tab === "admins" ? "active" : "ghost"} onClick={() => setTab("admins")}>Админы</button>
        )}
      </nav>
      {tab === "payroll" && isManager && <Payroll />}
      {tab === "rates" && isManager && <Rates owner={admin.role === "owner"} />}
      {tab === "batches" && <BakeryBatches />}
      {tab === "orders" && <BakeryOrders />}
      {tab === "products" && <BakeryProducts canEdit={isManager} />}
      {tab === "builder" && <FormulaBuilder canEdit={true} />}
      {tab === "admins" && admin.role === "owner" && <Admins />}
    </div>
  );
}

function Payroll() {
  const initial = monthRange();
  const [from, setFrom] = useState(initial.from);
  const [to, setTo] = useState(initial.to);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  async function load(event) {
    event?.preventDefault();
    setError("");
    try {
      setData(await api(`/api/payroll?from=${from}&to=${to}`));
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const zeroRates = (data?.rates || []).filter((rate) => Number(rate.rate_per_full_shift) === 0);

  function renderTable() {
    return(
    <>
      <section className="card">
        <h2>{data?.shop}</h2>
        <table>
          <thead>
            <tr>
              <th>Имя</th>
              {data?.shop === "ЦЕХ + КИТЧЕН" && (
              <>
              <th className="num">ЗП полное</th>
              <th className="num">ЗП цех</th>
              <th className="num">ЗП китчен</th>
              <th className="num">Смены Всего</th>
              <th className="num">Смены Цех</th>
              <th className="num">Смены Китчен</th>
              </>)
              }

              {data?.shop === "СПИРИДОНОВКА" && (
              <>
              <th className="num">ЗП полное</th>
              <th className="num">Смены</th>
              </>)
              }
            </tr>
          </thead>
          <tbody>
            {(data?.tsehKitchen || []).map((row) => (
              <tr key={row.userId}>
                <td>{row.name}</td>
                <td className="num">{money(row.full)}</td>
                <td className="num">{money(row.tseh)}</td>
                <td className="num">{money(row.kitchen)}</td>
                <td className="num">{row.shifts}</td>
                <td className="num">{row.tseh_shifts}</td>
                <td className="num">{row.kitchen_shifts}</td>
              </tr>
            ))}
            {data && data.tsehKitchen.length === 0 && (
              <tr><td colSpan={4} className="muted">Смен за период нет</td></tr>
            )}
          </tbody>
        </table>
      </section>
    </>)
  }
  return (
    <>
      <form className="card row" onSubmit={load}>
        <label>
          С
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label>
          По
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <button type="submit">Показать</button>
      </form>
      {error && <p className="error">{error}</p>}
      {zeroRates.length > 0 && (
        <p className="warn">Ставка 0 у точек: {zeroRates.map((rate) => POINT_LABEL[rate.point] || rate.point).join(", ")}. Зарплата по ним будет нулевой, пока владелец не задаст ставку за полную смену.</p>
      )}
      {renderTable()}
    </>
  );
}

function Rates({ owner }) {
  const [rates, setRates] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    api("/api/rates")
      .then((rows) => {
        setRates(rows);
        setDrafts(Object.fromEntries(rows.map((row) => [row.point, String(row.rate_per_full_shift)])));
      })
      .catch((err) => setError(err.message));
  }, []);

  async function save(point) {
    setError("");
    setSaved("");
    try {
      const updated = await api(`/api/rates/${encodeURIComponent(point)}`, {
        method: "PUT",
        body: JSON.stringify({ rate_per_full_shift: Number(drafts[point]) }),
      });
      setRates((prev) => prev.map((row) => (row.point === point ? updated : row)));
      setSaved(POINT_LABEL[point] || point);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="card">
      <h2>Ставка за полную смену</h2>
      <p className="muted">Смена 0.5 считается как половина ставки. Доля берётся из уже записанных смен бота.</p>
      {error && <p className="error">{error}</p>}
      {saved && <p>Сохранено: {saved}</p>}
      <table>
        <thead>
          <tr>
            <th>Точка</th>
            <th>Ставка, ₽</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rates.map((rate) => (
            <tr key={rate.point}>
              <td>{POINT_LABEL[rate.point] || rate.point}</td>
              <td>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={drafts[rate.point] ?? ""}
                  disabled={!owner}
                  onChange={(e) => setDrafts((prev) => ({ ...prev, [rate.point]: e.target.value }))}
                />
              </td>
              <td>{owner && <button type="button" onClick={() => save(rate.point)}>Сохранить</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Admins() {
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");

  function load() {
    api("/api/admins").then(setRows).catch((err) => setError(err.message));
  }

  useEffect(load, []);

  async function setStatus(id, status) {
    setError("");
    try {
      const updated = await api(`/api/admins/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      setRows((prev) => prev.map((row) => (row.id === id ? updated : row)));
    } catch (err) {
      setError(err.message);
    }
  }

  async function removeAdmin(row) {
    if (!window.confirm(`Удалить пользователя «${row.full_name}»?`)) return;
    setError("");
    try {
      await api(`/api/admins/${row.id}`, { method: "DELETE" });
      setRows((prev) => prev.filter((item) => item.id !== row.id));
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="card">
      <h2>Верификация</h2>
      <p className="muted">Новые админы не видят зарплаты, пока вы не подтвердите профиль.</p>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Имя</th>
            <th>Логин</th>
            <th>Роль</th>
            <th>Статус</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{row.full_name}</td>
              <td>{row.login}</td>
              <td>{ROLE_LABEL[row.role] || row.role}</td>
              <td><span className={`badge ${row.status}`}>{row.status}</span></td>
              <td>
                {row.role !== "owner" && (
                  <div className="row">
                    <button className="ok" type="button" onClick={() => setStatus(row.id, "approved")}>Подтвердить</button>
                    <button className="bad" type="button" onClick={() => setStatus(row.id, "rejected")}>Отклонить</button>
                    <button className="ghost" type="button" onClick={() => removeAdmin(row)}>Удалить</button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}