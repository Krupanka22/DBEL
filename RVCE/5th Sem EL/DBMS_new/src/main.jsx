import React, { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

const navigation = [
  ["Overview", "⌂"],
  ["Live Monitoring", "◉"],
  ["Database Tables", "▦"],
  ["Analytics", "⌁"],
  ["Settings", "⚙"],
];
const tableKeys = {
  Trains: "train_id", Coaches: "coach_id", Compartments: "compartment_id",
  Sensors: "sensor_id", Sensor_Readings: "reading_id", Events: "event_id",
  Alerts: "alert_id", Incidents: "incident_id", Sensor_Faults: "fault_id",
  Recovery_Records: "recovery_id",
};
const shortName = (name) => name.replaceAll("_", " ");
const valueText = (value) => value === null || value === undefined || value === "" ? "—" : String(value);

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { message = (await response.json()).detail || message; } catch { /* use status text */ }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

function App() {
  const [page, setPage] = useState("Overview");
  const [status, setStatus] = useState(null);
  const [catalog, setCatalog] = useState([]);
  const [groups, setGroups] = useState({});
  const [relationships, setRelationships] = useState({ entities: [], relationships: [] });
  const [table, setTable] = useState("Trains");
  const [view, setView] = useState("Explorer");
  const [result, setResult] = useState({ rows: [], columns: [], total: 0 });
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("");
  const [direction, setDirection] = useState("desc");
  const [pageNumber, setPageNumber] = useState(1);
  const [pageSize] = useState(12);
  const [selected, setSelected] = useState([]);
  const [focusRow, setFocusRow] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [settings, setSettings] = useState(null);
  const [intervalInput, setIntervalInput] = useState("5");
  const [dateStart, setDateStart] = useState("");
  const [dateEnd, setDateEnd] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api("/api/status")); } catch (issue) { setError(issue.message); }
  }, []);

  useEffect(() => {
    Promise.all([api("/api/tables"), api("/api/relationships"), api("/api/settings"), api("/api/status")])
      .then(([tableData, relationData, settingsData, statusData]) => {
        setCatalog(tableData.tables);
        setGroups(tableData.groups);
        setRelationships(relationData);
        setSettings(settingsData);
        setIntervalInput(String(settingsData.interval_seconds));
        setStatus(statusData);
      })
      .catch((issue) => setError(issue.message));
    const timer = window.setInterval(refreshStatus, 15000);
    return () => window.clearInterval(timer);
  }, [refreshStatus]);

  const loadRows = useCallback(async () => {
    if (page !== "Database Tables" || view !== "Explorer") return;
    setBusy(true);
    try {
      const params = new URLSearchParams({
        search, sort, direction, page: String(pageNumber), page_size: String(pageSize),
      });
      if (focusRow !== null) params.set("row_id", String(focusRow));
      setResult(await api(`/api/tables/${encodeURIComponent(table)}/rows?${params}`));
      setSelected([]);
      setError("");
    } catch (issue) { setError(issue.message); }
    finally { setBusy(false); }
  }, [direction, focusRow, page, pageNumber, pageSize, search, sort, table, view]);

  useEffect(() => { loadRows(); }, [loadRows]);

  useEffect(() => {
    if (page !== "Analytics") return;
    api("/api/analytics").then(setAnalytics).catch((issue) => setError(issue.message));
  }, [page]);

  const chooseTable = (name, rowId = null) => {
    setTable(name);
    setFocusRow(rowId);
    setPageNumber(1);
    setSearch("");
    setSort("");
    setView("Explorer");
    setPage("Database Tables");
  };

  const performDelete = async (ids) => {
    if (!ids.length || !window.confirm(`Delete ${ids.length} selected ${ids.length === 1 ? "record" : "records"} from this local SQLite database? Firebase will not be changed.`)) return;
    try {
      await api(`/api/tables/${encodeURIComponent(table)}/rows?${ids.map((id) => `ids=${encodeURIComponent(id)}`).join("&")}`, { method: "DELETE" });
      setNotice("Local records deleted. Remote Firebase data is unchanged.");
      setSelected([]);
      await loadRows();
      await refreshStatus();
    } catch (issue) { setError(issue.message); }
  };

  const exportTable = () => {
    window.location.href = `/api/export/${encodeURIComponent(table)}`;
  };

  const deleteRange = async () => {
    if (!dateStart || !dateEnd) return setError("Choose both dates for the deletion range.");
    if (!window.confirm(`Permanently remove local sensor readings from ${dateStart} through ${dateEnd}?`)) return;
    try {
      const data = await api("/api/maintenance/delete-range", {
        method: "POST", body: JSON.stringify({ start: dateStart, end: dateEnd }),
      });
      setNotice(`${data.deleted} local sensor readings deleted. Firebase was not changed.`);
      await refreshStatus();
    } catch (issue) { setError(issue.message); }
  };

  const clearDatabase = async () => {
    if (!window.confirm("Clear all ten local database tables? This cannot be undone. Firebase records will remain untouched.")) return;
    try {
      await api("/api/maintenance/clear", { method: "POST" });
      setNotice("Local database cleared. Previously deleted Firebase records will not be re-imported.");
      await refreshStatus();
      await loadRows();
      const data = await api("/api/tables");
      setCatalog(data.tables);
    } catch (issue) { setError(issue.message); }
  };

  const saveSettings = async (event) => {
    event.preventDefault();
    try {
      const data = await api("/api/settings", {
        method: "PUT", body: JSON.stringify({ interval_seconds: intervalInput }),
      });
      setIntervalInput(String(data.interval_seconds));
      setNotice("Historical logging interval saved.");
      setSettings((current) => ({ ...current, interval_seconds: data.interval_seconds }));
    } catch (issue) { setError(issue.message); }
  };

  const downloadBackup = async () => {
    try {
      const response = await fetch("/api/maintenance/backup", { method: "POST" });
      if (!response.ok) throw new Error("Could not create database backup.");
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "railway-backup.zip";
      anchor.click();
      URL.revokeObjectURL(url);
      setNotice("A local SQLite backup and import protection state were downloaded.");
    } catch (issue) { setError(issue.message); }
  };

  const title = page === "Database Tables" ? "Database Explorer" : page;
  const countTotal = status ? Object.values(status.counts).reduce((sum, count) => sum + count, 0) : 0;
  const selectedTable = catalog.find((item) => item.name === table);
  const pageCount = Math.max(1, Math.ceil(result.total / pageSize));

  return (
    <div className="app-shell flex min-h-screen bg-slate-950 text-slate-100">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R<span>·</span></div>
          <div><strong>RAIL<span>OS</span></strong><small>MONITORING SUITE</small></div>
        </div>
        <div className="workspace-label">WORKSPACE</div>
        <nav className="nav-list" aria-label="Main navigation">
          {navigation.map(([label, icon]) => (
            <button key={label} className={`nav-item ${page === label ? "active" : ""}`}
              aria-label={label} onClick={() => { setPage(label); setError(""); setNotice(""); }}>
              <span className="nav-icon">{icon}</span><span>{label}</span>
              {page === label && <span className="nav-current" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="connection-card">
            <span className={`status-dot ${status?.connection?.connection === "Connected" ? "online" : ""}`} />
            <div><strong>{status?.connection?.connection || "Connecting…"}</strong><small>Firebase read-only stream</small></div>
          </div>
          <div className="version">RAIL OBSERVATORY <span>v1.0</span></div>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumbs"><span>RAIL OBSERVATORY</span><b>/</b><strong>{title}</strong></div>
          <div className="topbar-right">
            <div className="system-pill"><span className="status-dot online" /> LOCAL DATABASE</div>
            <div className="avatar">RO</div>
          </div>
        </header>
        <div className="page-wrap">
          <div className="page-heading">
            <div><div className="eyebrow">RAILWAY OPERATIONS PLATFORM</div><h1>{title}</h1>
              <p>{page === "Overview" ? "A clear view of your railway telemetry and local data." :
                page === "Database Tables" ? "Explore normalized records, relationships and local history." :
                page === "Live Monitoring" ? "Latest measurements received from your configured Firebase database." :
                page === "Analytics" ? "SQL-backed insights from verified readings and recorded events." :
                "Manage local data retention and sampling preferences."}</p>
            </div>
            <div className="heading-meta"><span className="pulse-ring" /> <span>LOCAL SQLITE</span></div>
          </div>
          {error && <div className="notice error-notice"><span>!</span>{error}<button onClick={() => setError("")}>×</button></div>}
          {notice && <div className="notice success-notice"><span>✓</span>{notice}<button onClick={() => setNotice("")}>×</button></div>}

          {page === "Overview" && <Overview status={status} countTotal={countTotal} catalog={catalog}
            relationships={relationships} go={chooseTable} openTables={() => setPage("Database Tables")} />}
          {page === "Live Monitoring" && <LiveMonitoring status={status} go={chooseTable} />}
          {page === "Database Tables" && (
            <section className="database-layout">
              <aside className="table-sidebar panel">
                <div className="side-section-head"><div className="eyebrow">SCHEMA</div><span className="count-badge">{catalog.length}</span></div>
                {Object.entries(groups).map(([groupName, names]) => (
                  <div className="table-group" key={groupName}>
                    <div className="group-heading">{groupName}</div>
                    {names.map((name) => {
                      const count = catalog.find((item) => item.name === name)?.count || 0;
                      return <button className={`schema-link ${table === name ? "selected" : ""}`}
                        key={name} onClick={() => chooseTable(name)}>
                        <span className="table-glyph">▦</span><span>{shortName(name)}</span><small>{count}</small>
                      </button>;
                    })}
                  </div>
                ))}
                <button className="relationship-shortcut" onClick={() => setView(view === "ER Model" ? "Explorer" : "ER Model")}>
                  <span>⌘</span> {view === "ER Model" ? "Back to tables" : "View ER diagram"} <b>↗</b>
                </button>
              </aside>
              <div className="database-content">
                <div className="view-tabs">
                  <button className={view === "Explorer" ? "current" : ""} onClick={() => setView("Explorer")}>Table explorer</button>
                  <button className={view === "ER Model" ? "current" : ""} onClick={() => setView("ER Model")}>ER relationships</button>
                </div>
                {view === "Explorer" ? (
                  <div className="panel data-panel">
                    <div className="data-toolbar">
                      <div><h2>{shortName(table)}</h2><p>{selectedTable?.count || 0} records <span className="muted-dot">·</span> {selectedTable?.columns.length || 0} columns</p></div>
                      <div className="toolbar-actions">
                        <button className="button secondary" onClick={exportTable}>⇩ <span>Export CSV</span></button>
                        <button className="button danger-outline" disabled={!selected.length} onClick={() => performDelete(selected)}>⌫ <span>Delete selected</span></button>
                      </div>
                    </div>
                    <div className="table-tools">
                      <label className="search-field"><span>⌕</span><input value={search} placeholder="Search records..." onChange={(event) => { setSearch(event.target.value); setPageNumber(1); setFocusRow(null); }} /><kbd>↵</kbd></label>
                      {focusRow !== null && <button className="filter-chip" onClick={() => setFocusRow(null)}>Record #{focusRow} <b>×</b></button>}
                      <span className="records-count">{result.total.toLocaleString()} total records</span>
                    </div>
                    <div className="table-scroll">
                      <table className="records-table">
                        <thead><tr>
                          <th className="check-col"><input type="checkbox" aria-label="Select all rows"
                            checked={result.rows.length > 0 && selected.length === result.rows.length}
                            onChange={(event) => setSelected(event.target.checked ? result.rows.map((row) => row[tableKeys[table]]) : [])} /></th>
                          {result.columns.map((column) => <th key={column.name} onClick={() => {
                            setSort(column.name); setDirection(sort === column.name && direction === "asc" ? "desc" : "asc");
                          }}><span>{column.name.replaceAll("_", " ")}</span>{column.primary_key && <i className="key-badge">PK</i>}
                            {column.foreign_key && <i className="key-badge fk">FK</i>}
                            <span className="sort-mark">{sort === column.name ? (direction === "asc" ? "↑" : "↓") : "↕"}</span></th>)}
                          <th className="action-head">ACTION</th>
                        </tr></thead>
                        <tbody>
                          {result.rows.map((row) => <tr key={row[tableKeys[table]]}>
                            <td><input type="checkbox" checked={selected.includes(row[tableKeys[table]])}
                              onChange={(event) => setSelected((current) => event.target.checked
                                ? [...current, row[tableKeys[table]]] : current.filter((id) => id !== row[tableKeys[table]]))} /></td>
                            {result.columns.map((column) => {
                              const fk = column.foreign_key;
                              return <td key={column.name} className={column.primary_key ? "primary-cell" : ""}>
                                {fk && row[column.name] !== null
                                  ? <button className="fk-link" title={`Explore ${fk.table} record ${row[column.name]}`}
                                    onClick={() => chooseTable(fk.table, row[column.name])}>{valueText(row[column.name])} ↗</button>
                                  : <span className={row[column.name] === null ? "null-value" : ""}>{valueText(row[column.name])}</span>}
                              </td>;
                            })}
                            <td><button className="icon-button delete-row" aria-label="Delete record"
                              onClick={() => performDelete([row[tableKeys[table]]])}>⌫</button></td>
                          </tr>)}
                          {!result.rows.length && <tr><td className="empty-row" colSpan={result.columns.length + 2}>
                            <div className="empty-icon">▤</div><strong>{busy ? "Loading records…" : "No records yet"}</strong>
                            <span>Records appear here when actual Firebase data is received.</span>
                          </td></tr>}
                        </tbody>
                      </table>
                    </div>
                    <div className="table-footer"><span>Showing {result.total ? (pageNumber - 1) * pageSize + 1 : 0}–{Math.min(pageNumber * pageSize, result.total)} of {result.total}</span>
                      <div className="pagination"><button disabled={pageNumber <= 1} onClick={() => setPageNumber(pageNumber - 1)}>←</button>
                        <span>Page <b>{pageNumber}</b> of {pageCount}</span>
                        <button disabled={pageNumber >= pageCount} onClick={() => setPageNumber(pageNumber + 1)}>→</button></div>
                    </div>
                    <div className="table-footnote"><span>i</span> Foreign keys link to related records. Deletion is local and respects database constraints.</div>
                  </div>
                ) : <ERDiagram relationships={relationships} go={chooseTable} />}
              </div>
            </section>
          )}
          {page === "Analytics" && <Analytics data={analytics} />}
          {page === "Settings" && <Settings settings={settings} intervalInput={intervalInput}
            setIntervalInput={setIntervalInput} saveSettings={saveSettings} downloadBackup={downloadBackup}
            dateStart={dateStart} setDateStart={setDateStart} dateEnd={dateEnd} setDateEnd={setDateEnd}
            deleteRange={deleteRange} clearDatabase={clearDatabase} />}
        </div>
        <footer className="footer"><span>RAIL OBSERVATORY <b>·</b> LOCAL-FIRST MONITORING</span><span>SQLite · Referential integrity enabled</span></footer>
      </main>
    </div>
  );
}

function Overview({ status, countTotal, catalog, relationships, go, openTables }) {
  const metrics = [
    { label: "DATABASE RECORDS", value: countTotal, sub: "Across ten normalized tables", icon: "▦", tone: "cyan" },
    { label: "SENSORS TRACKED", value: status?.counts?.Sensors || 0, sub: "Registered from live sources", icon: "◉", tone: "blue" },
    { label: "RECORDED EVENTS", value: status?.counts?.Events || 0, sub: "Observed state changes", icon: "⌁", tone: "amber" },
    { label: "OPEN SENSOR FAULTS", value: status?.open_faults || 0, sub: "Measured range validation", icon: "△", tone: "red" },
  ];
  return <>
    <div className="metrics-grid">{metrics.map((item) => <div className="metric-card panel" key={item.label}>
      <div className="metric-top"><span>{item.label}</span><i className={`metric-icon ${item.tone}`}>{item.icon}</i></div>
      <strong className="metric-value">{Number(item.value).toLocaleString()}</strong><small>{item.sub}</small>
      <div className="metric-line" />
    </div>)}</div>
    <div className="overview-grid">
      <section className="panel overview-main">
        <div className="section-title"><div><div className="eyebrow">SYSTEM OVERVIEW</div><h2>Monitoring at a glance</h2></div>
          <button className="text-button" onClick={openTables}>Open database explorer <span>→</span></button></div>
        <div className="overview-visual">
          <div className="visual-orbit orbit-one" /><div className="visual-orbit orbit-two" />
          <div className="train-illustration"><div className="train-top"><span /><span /><span /></div>
            <div className="train-body"><div className="train-window" /><div className="train-window" /><div className="train-window" /><div className="train-door" /></div>
            <div className="train-base" /><div className="train-wheel left" /><div className="train-wheel right" /></div>
          <div className="visual-label label-top"><i /> DATA INGESTION <b>{status?.connection?.connection || "Waiting"}</b></div>
          <div className="visual-label label-bottom"><i /> LATEST READING <b>{status?.latest_reading ? new Date(status.latest_reading).toLocaleString() : "No readings yet"}</b></div>
          <div className="visual-coordinate">53° 20' 0.000" N<br />06° 15' 0.000" W</div>
        </div>
        <div className="table-overview">
          <div className="section-title compact"><div><div className="eyebrow">NORMALIZED SCHEMA</div><h3>Database tables</h3></div>
            <button className="icon-button" onClick={openTables}>↗</button></div>
          <div className="mini-table-grid">{catalog.slice(0, 6).map((item) => <button key={item.name} className="mini-table"
            onClick={() => go(item.name)}><span className="mini-table-icon">▤</span><span>{shortName(item.name)}</span><b>{item.count}</b></button>)}</div>
          <button className="all-tables-button" onClick={openTables}>View all 10 tables <span>→</span></button>
        </div>
      </section>
      <aside className="overview-rail">
        <section className="panel status-panel">
          <div className="section-title compact"><div><div className="eyebrow">CONNECTION</div><h3>Firebase status</h3></div><i className={`connection-icon ${status?.connection?.connection === "Connected" ? "connected" : ""}`}>⌁</i></div>
          <div className="status-banner"><span className={`status-dot ${status?.connection?.connection === "Connected" ? "online" : ""}`} />
            <div><strong>{status?.connection?.connection || "Loading…"}</strong><small>{status?.connection?.error || (status?.connection?.connection === "Not configured" ? "Add a database URL to enable sync." : "Read-only connection · Local storage")}</small></div>
          </div>
          <div className="status-stats"><div><small>LOCAL RECORDS</small><strong>{countTotal.toLocaleString()}</strong></div><div><small>LAST SYNC</small><strong>{status?.connection?.last_sync ? new Date(status.connection.last_sync).toLocaleTimeString() : "—"}</strong></div></div>
          <div className="source-note"><span>i</span> Firebase records are never modified by this dashboard.</div>
        </section>
        <section className="panel relations-panel">
          <div className="section-title compact"><div><div className="eyebrow">DATA MODEL</div><h3>Relationships</h3></div><button className="icon-button" onClick={openTables}>↗</button></div>
          <div className="relation-preview">
            {relationships.relationships.slice(0, 5).map((edge, index) => <div key={`${edge.from}-${edge.to}-${index}`}
              className="relation-row"><button onClick={() => go(edge.from)}>{shortName(edge.from)}</button><span>1 ──→ N</span><button onClick={() => go(edge.to)}>{shortName(edge.to)}</button></div>)}
          </div>
          <button className="all-tables-button" onClick={openTables}>Explore ER diagram <span>→</span></button>
        </section>
      </aside>
    </div>
  </>;
}

function LiveMonitoring({ status, go }) {
  const [records, setRecords] = useState([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const load = () => api("/api/live").then((data) => { if (active) setRecords(data.records); })
      .catch((issue) => { if (active) setError(issue.message); });
    load();
    const timer = window.setInterval(load, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  return <section className="panel live-panel">
    <div className="section-title"><div><div className="eyebrow">LIVE DATA FEED</div><h2>Current sensor state</h2><p>Latest locally stored measurements, refreshed every five seconds.</p></div>
      <span className={`live-badge ${status?.connection?.connection === "Connected" ? "live" : ""}`}><i /> {status?.connection?.connection || "Connecting"}</span></div>
    {error && <div className="inline-error">{error}</div>}
    <div className="live-grid">{records.map((item) => <button key={item.sensor_id} className="live-card"
      onClick={() => go("Sensor_Readings")}><div className="live-card-top"><span>{item.sensor_name}</span><i className="sensor-wave">⌁</i></div>
      <strong>{valueText(item.sensor_value)} <small>{valueText(item.measurement_unit)}</small></strong>
      <div className="live-card-foot"><span>{item.train_name} · Coach {item.coach_number}</span><time>{item.recorded_at ? new Date(item.recorded_at).toLocaleTimeString() : "—"}</time></div>
      <div className={`validity ${item.is_valid ? "" : "invalid"}`}>{item.is_valid ? "WITHIN VALID RANGE" : "OUTSIDE VALID RANGE"}</div>
    </button>)}
      {!records.length && <div className="empty-state"><div className="empty-icon">◉</div><strong>No live readings available</strong>
        <span>{status?.connection?.connection === "Not configured" ? "Configure Firebase Realtime Database to start receiving real sensor data." : "Waiting for a reading from the configured data source."}</span></div>}
    </div>
  </section>;
}

function ERDiagram({ relationships, go }) {
  return <section className="panel er-panel">
    <div className="section-title"><div><div className="eyebrow">RELATIONAL MODEL</div><h2>Entity relationship diagram</h2>
      <p>Generated from SQLite foreign keys. Select an entity to inspect its records.</p></div><span className="er-count">{relationships.entities.length} entities · {relationships.relationships.length} relations</span></div>
    <div className="er-legend"><span><i className="legend-line" /> One-to-many relationship</span><span><i className="legend-pk">PK</i> Primary key</span><span><i className="legend-fk">FK</i> Foreign key</span></div>
    <div className="er-map">
      <div className="er-column">
        {["Trains", "Coaches", "Compartments", "Sensors"].map((name) => <EntityCard key={name} name={name} catalog={relationships} go={go} />)}
      </div>
      <div className="er-connectors">
        {relationships.relationships.map((edge, index) => <button key={`${edge.from}-${edge.to}-${index}`}
          className="er-relation" onClick={() => go(edge.to)}><span>{shortName(edge.from)}</span><i>1 ──────→ N</i><b>{shortName(edge.to)}</b></button>)}
      </div>
      <div className="er-column">
        {["Sensor_Readings", "Events", "Alerts", "Incidents", "Sensor_Faults", "Recovery_Records"].map((name) =>
          <EntityCard key={name} name={name} catalog={relationships} go={go} />)}
      </div>
    </div>
    <div className="er-footnote">All links reflect enforced SQLite foreign-key constraints. Delete operations are restricted when related records exist.</div>
  </section>;
}

function EntityCard({ name, catalog, go }) {
  const table = catalog.entities.find((entity) => entity.name === name);
  return <button className="entity-card" onClick={() => go(name)}>
    <span className="entity-head"><i>▦</i><strong>{shortName(name)}</strong><b>TABLE</b></span>
    <span className="entity-key"><i className="legend-pk">PK</i>{table?.primary_key}</span>
    {catalog.relationships.filter((edge) => edge.to === name).slice(0, 2).map((edge, index) =>
      <span className="entity-key" key={`${edge.column}-${index}`}><i className="legend-fk">FK</i>{edge.column}</span>)}
  </button>;
}

function MiniChart({ title, subtitle, points, unit, color = "#4dd6d0" }) {
  const values = points.map((point) => Number(point.sensor_value)).filter(Number.isFinite);
  const min = values.length ? Math.min(...values) : null;
  const max = values.length ? Math.max(...values) : null;
  const normalized = points.map((point, index) => {
    const value = Number(point.sensor_value);
    const x = points.length <= 1 ? 50 : 8 + (index / (points.length - 1)) * 84;
    const y = 82 - ((value - min) / (max - min || 1)) * 62;
    return `${x},${y}`;
  }).join(" ");
  return <section className="panel chart-panel"><div className="chart-heading"><div><h3>{title}</h3><p>{subtitle}</p></div>
    {values.length > 0 && <strong>{values[values.length - 1]} <small>{unit}</small></strong>}</div>
    <div className="chart-area"><div className="chart-y-labels"><span>{values.length ? max : "—"}</span><span>{values.length ? ((max + min) / 2).toFixed(1) : "—"}</span><span>{values.length ? min : "—"}</span></div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`${title} trend`}>
        {[20, 51, 82].map((y) => <line key={y} x1="5" x2="95" y1={y} y2={y} className="chart-gridline" />)}
        {values.length > 1 && <><polygon points={`8,84 ${normalized} 92,84`} fill={`${color}18`} /><polyline points={normalized} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" /></>}
        {values.map((value, index) => {
          const x = values.length <= 1 ? 50 : 8 + (index / (values.length - 1)) * 84;
          const y = 82 - ((value - min) / (max - min || 1)) * 62;
          return <circle key={`${index}-${value}`} cx={x} cy={y} r="1.5" fill={color} />;
        })}
      </svg>
      {!points.length && <div className="chart-empty">No historical data yet</div>}
    </div><div className="chart-x-labels"><span>Earlier</span><span>Recorded history</span><span>Latest</span></div>
  </section>;
}

function Analytics({ data }) {
  if (!data) return <div className="panel loading-panel">Loading SQL analytics…</div>;
  const temperature = data.temperature.slice(-40);
  const smoke = data.smoke.slice(-40);
  const totalEvents = data.event_severity.reduce((sum, item) => sum + item.total, 0);
  const recoveryPercent = data.recovery.total ? Math.round(data.recovery.successful / data.recovery.total * 100) : 0;
  return <>
    <div className="analytics-summary">
      <div className="metric-card panel"><div className="metric-top"><span>RECORDED EVENTS</span><i className="metric-icon amber">⌁</i></div><strong className="metric-value">{totalEvents}</strong><small>From actual source events and observed changes</small></div>
      <div className="metric-card panel"><div className="metric-top"><span>COACHES WITH INCIDENTS</span><i className="metric-icon blue">▤</i></div><strong className="metric-value">{data.coach_incidents.filter((item) => item.total).length}</strong><small>Grouped through relational SQL joins</small></div>
      <div className="metric-card panel"><div className="metric-top"><span>RECOVERY SUCCESS</span><i className="metric-icon cyan">✓</i></div><strong className="metric-value">{recoveryPercent}<small>%</small></strong><small>{data.recovery.successful} verified / {data.recovery.total} recorded recoveries</small></div>
    </div>
    <div className="analytics-grid"><MiniChart title="Temperature trends" subtitle="Valid historical samples · by recorded time" points={temperature} unit="°C" />
      <MiniChart title="Smoke readings" subtitle="Raw sensor values · no generated thresholds" points={smoke} unit="ADC" color="#eeb760" /></div>
    <div className="analytics-grid">
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">EVENT ANALYSIS</div><h3>Events by severity</h3></div></div>
        {data.event_severity.length ? data.event_severity.map((item) => <div className="bar-row" key={item.severity}><span className={`severity-dot ${item.severity.toLowerCase()}`} /> <span>{item.severity}</span>
          <div className="bar-track"><i style={{ width: `${Math.max(4, item.total / Math.max(...data.event_severity.map((entry) => entry.total)) * 100)}%` }} /></div><b>{item.total}</b></div>)
          : <p className="empty-inline">No recorded events available.</p>}
      </section>
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">RELIABILITY</div><h3>Incidents by coach</h3></div></div>
        {data.coach_incidents.filter((item) => item.total).length ? data.coach_incidents.filter((item) => item.total).map((item) =>
          <div className="coach-row" key={`${item.train_name}-${item.coach_number}`}><span className="coach-chip">{item.coach_number}</span><span>{item.train_name}</span><b>{item.total} incidents</b></div>)
          : <p className="empty-inline">No incident data available.</p>}
      </section>
    </div>
    <div className="analytics-grid">
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">TEMPERATURE SUMMARY</div><h3>Coach-wise average</h3></div></div>
        {data.temperature_by_coach.length ? data.temperature_by_coach.map((item) =>
          <div className="coach-row" key={`${item.train_name}-${item.coach_number}`}><span className="coach-chip">{item.coach_number}</span>
            <span>{item.train_name} · {item.samples} samples</span><b>{valueText(item.average_c)} °C</b></div>)
          : <p className="empty-inline">No valid temperature readings available.</p>}
      </section>
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">EMERGENCY EVENTS</div><h3>Emergency frequency</h3></div></div>
        {data.emergency_frequency.length ? data.emergency_frequency.map((item) =>
          <div className="coach-row" key={`${item.train_name}-${item.coach_number}`}><span className="coach-chip">{item.coach_number}</span>
            <span>{item.train_name}</span><b>{item.total} activations</b></div>)
          : <p className="empty-inline">No emergency or chain events recorded.</p>}
      </section>
    </div>
    <div className="analytics-grid">
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">FAULT MONITORING</div><h3>Sensor faults</h3></div><span className="count-badge">{data.faults.length}</span></div>
        {data.faults.length ? data.faults.slice(0, 6).map((fault, index) => <div className="simple-row" key={`${fault.sensor_name}-${index}`}><span>{fault.sensor_name}</span><small>{fault.fault_type}</small><b className={fault.fault_status === "open" ? "text-danger" : "text-good"}>{fault.fault_status}</b></div>)
          : <p className="empty-inline">No measured sensor faults recorded.</p>}
      </section>
      <section className="panel analytics-list"><div className="section-title compact"><div><div className="eyebrow">DOOR STATE HISTORY</div><h3>Observed transitions</h3></div></div>
        {data.door_transitions.length ? data.door_transitions.slice(0, 6).map((event, index) => <div className="simple-row" key={`${event.event_type}-${index}`}><span>{event.event_type}</span><small>{new Date(event.event_timestamp).toLocaleString()}</small><b>{event.severity}</b></div>)
          : <p className="empty-inline">No door transitions recorded.</p>}
      </section>
    </div>
  </>;
}

function Settings({ settings, intervalInput, setIntervalInput, saveSettings, downloadBackup,
  dateStart, setDateStart, dateEnd, setDateEnd, deleteRange, clearDatabase }) {
  return <div className="settings-layout">
    <div className="settings-main">
      <section className="panel settings-card"><div className="settings-icon">◷</div><div className="settings-copy">
        <div className="eyebrow">DATA COLLECTION</div><h2>Historical logging interval</h2>
        <p>Choose how often the latest observed Firebase sensor state is recorded in local SQLite.</p>
        <form className="interval-form" onSubmit={saveSettings}><label htmlFor="interval">Capture interval</label>
          <div><input id="interval" type="number" min="1" max="3600" value={intervalInput}
            onChange={(event) => setIntervalInput(event.target.value)} /><span>seconds</span>
            <button className="button primary" type="submit">Save interval</button></div>
          <small>1–3600 seconds. Only actual received measurements are stored.</small>
        </form></div></section>
      <section className="panel settings-card"><div className="settings-icon">⇩</div><div className="settings-copy">
        <div className="eyebrow">LOCAL BACKUP</div><h2>Download database backup</h2>
        <p>Export a consistent SQLite snapshot together with the local import-protection state.</p>
        <button className="button secondary" onClick={downloadBackup}>⇩ <span>Create backup ZIP</span></button>
      </div></section>
      <section className="panel settings-card"><div className="settings-icon amber-icon">⌗</div><div className="settings-copy">
        <div className="eyebrow">LOCAL RETENTION</div><h2>Delete sensor readings by date</h2>
        <p>Remove historical sensor readings from this local database. Related records may prevent deletion.</p>
        <div className="date-range"><label>From <input type="date" value={dateStart} onChange={(event) => setDateStart(event.target.value)} /></label>
          <label>Through <input type="date" value={dateEnd} onChange={(event) => setDateEnd(event.target.value)} /></label>
          <button className="button danger-outline" onClick={deleteRange}>Delete range</button></div>
      </div></section>
      <section className="panel settings-card destructive-card"><div className="settings-icon red-icon">!</div><div className="settings-copy">
        <div className="eyebrow">DANGER ZONE</div><h2>Clear local database</h2>
        <p>Delete every record in all ten SQLite tables. Firebase data remains unchanged and deleted source records stay excluded from future imports.</p>
        <button className="button danger" onClick={clearDatabase}>Clear all local tables</button>
      </div></section>
    </div>
    <aside className="settings-aside">
      <section className="panel settings-status"><div className="eyebrow">SOURCE CONNECTION</div><h3>Firebase Realtime Database</h3>
        <div className="status-banner"><span className={`status-dot ${settings?.connection?.connection === "Connected" ? "online" : ""}`} />
          <div><strong>{settings?.connection?.connection || "Loading…"}</strong>
            <small>{settings?.firebase_configured ? "URL configured · read-only access" : "No URL configured"}</small></div></div>
        {!settings?.firebase_configured && <p className="config-hint">Set FIREBASE_DATABASE_URL in your local <code>.env</code> file to enable data ingestion.</p>}
      </section>
      <section className="panel privacy-panel"><div className="privacy-shield">◇</div><h3>Local-first by design</h3>
        <p>All CRUD and maintenance operations affect only the SQLite database on this machine. Firebase is read-only.</p>
        <div className="privacy-points"><span>✓ Foreign keys enforced</span><span>✓ No synthetic records</span><span>✓ Import tombstones retained</span></div>
      </section>
    </aside>
  </div>;
}

createRoot(document.getElementById("root")).render(<App />);
