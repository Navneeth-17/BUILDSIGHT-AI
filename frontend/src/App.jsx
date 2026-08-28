import { useEffect, useMemo, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const tabs = ["Dashboard", "History", "Map", "Authorities"];

const severityColors = {
  LOW: "#10b981",
  MEDIUM: "#f59e0b",
  HIGH: "#ef4444",
  CRITICAL: "#991b1b",
};

function App() {
  const [activeTab, setActiveTab] = useState("Dashboard");
  const [file, setFile] = useState(null);
  const [siteName, setSiteName] = useState("");
  const [address, setAddress] = useState("");
  const [location, setLocation] = useState({ latitude: null, longitude: null });
  const [result, setResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [selectedInspection, setSelectedInspection] = useState(null);
  const [reports, setReports] = useState([]);
  const [user, setUser] = useState(() => {
    const stored = localStorage.getItem("buildsight-user");
    return stored ? JSON.parse(stored) : null;
  });
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [authMode, setAuthMode] = useState("login");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");

  useEffect(() => {
    fetchHistory();
    if (user?.token) {
      fetchReports(user.token);
    }
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [user, previewUrl]);

  const summaryCards = useMemo(() => {
    if (!result) return [];
    return [
      { label: "Safety score", value: `${result.safety_score}/100` },
      { label: "Severity", value: result.severity },
      { label: "Hazards", value: result.summary?.hazard_count ?? 0 },
      { label: "Detections", value: result.summary?.total_detections ?? 0 },
    ];
  }, [result]);

  const dashboardStats = useMemo(() => {
    const scores = history.map((item) => Number(item.score)).filter((score) => Number.isFinite(score));
    const unsafe = history.filter((item) => ["MEDIUM", "HIGH", "CRITICAL"].includes(item.severity));
    return [
      { label: "Total inspections", value: history.length },
      { label: "Safe inspections", value: history.length - unsafe.length },
      { label: "Unsafe inspections", value: unsafe.length },
      { label: "Average score", value: scores.length ? `${Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length)}/100` : "--" },
      { label: "High / critical", value: history.filter((item) => ["HIGH", "CRITICAL"].includes(item.severity)).length },
    ];
  }, [history]);

  const fetchHistory = async () => {
    try {
      const response = await fetch(`${API_URL}/inspections`);
      if (!response.ok) throw new Error("Inspection history could not be loaded.");
      const data = await response.json();
      setHistory(data);
    } catch (caughtError) {
      setError(caughtError.message || "Backend unavailable.");
    }
  };

  const viewInspection = async (inspectionId) => {
    try {
      const response = await fetch(`${API_URL}/inspections/${inspectionId}`);
      if (!response.ok) throw new Error("Inspection details could not be loaded.");
      setSelectedInspection(await response.json());
    } catch (caughtError) {
      setError(caughtError.message);
    }
  };

  const isLocated = (item) => item.latitude !== null && item.longitude !== null && Number.isFinite(Number(item.latitude)) && Number.isFinite(Number(item.longitude));

  const fetchReports = async (token) => {
    try {
      const response = await fetch(`${API_URL}/reports`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error("Authority reports could not be loaded.");
      const data = await response.json();
      setReports(data);
    } catch (caughtError) {
      setError(caughtError.message || "Authority reports could not be loaded.");
    }
  };

  const handleAuth = async () => {
    if (!username || !password) {
      setError("Username and password are required.");
      return;
    }

    try {
      const endpoint = authMode === "login" ? "/auth/login" : "/auth/register";
      const response = await fetch(`${API_URL}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password, role: authMode === "register" ? "user" : undefined }),
      });

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || "Authentication failed.");
      }

      const data = await response.json();
      const nextUser = { username: data.username, token: data.token, role: data.role };
      setUser(nextUser);
      localStorage.setItem("buildsight-user", JSON.stringify(nextUser));
      setError("");
      setPassword("");
      fetchReports(data.token);
    } catch (caughtError) {
      setError(caughtError.message || "Authentication failed.");
    }
  };

  const handleFileChange = (event) => {
    const selected = event.target.files?.[0];
    if (!selected) return;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setFile(selected);
    setPreviewUrl(URL.createObjectURL(selected));
    setResult(null);
    setError("");
  };

  const saveInspection = async (inspectionResult) => {
    const payload = {
      site_name: siteName || "Unnamed site",
      address,
      original_filename: inspectionResult.filename,
      score: inspectionResult.safety_score,
      severity: inspectionResult.severity,
      detections: inspectionResult.detections,
      risk_factors: inspectionResult.risk_factors || [],
      recommendations: inspectionResult.recommendations,
      annotated_image: inspectionResult.annotated_image,
      latitude: location.latitude,
      longitude: location.longitude,
    };

    const response = await fetch(`${API_URL}/inspections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      throw new Error("Inspection could not be saved.");
    }

    await fetchHistory();
  };

  const captureLocation = () => {
    if (!navigator.geolocation) {
      setError("Geolocation is not available in this browser.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        setLocation({ latitude: Number(coords.latitude.toFixed(6)), longitude: Number(coords.longitude.toFixed(6)) });
        setError("");
      },
      () => setError("Location permission was not granted."),
      { enableHighAccuracy: true, timeout: 10000 }
    );
  };

  const handlePredict = async () => {
    if (!file) {
      setError("Please select a construction-site image first.");
      return;
    }

    setLoading(true);
    setError("");
    setResult(null);

    const formData = new FormData();
    formData.append("file", file);

    try {
      const response = await fetch(`${API_URL}/predict`, {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || "Prediction failed.");
      }

      const data = await response.json();
      setResult(data);
      await saveInspection(data);
    } catch (caughtError) {
      console.error(caughtError);
      setError(caughtError.message || "Could not connect to the BuildSight-AI backend.");
    } finally {
      setLoading(false);
    }
  };

  const updateReportStatus = async (reportId, nextStatus) => {
    if (!user?.token) return;
    try {
      const response = await fetch(`${API_URL}/reports/${reportId}/status`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${user.token}`,
        },
        body: JSON.stringify({ status: nextStatus, remarks: "Updated by dashboard operator." }),
      });
      if (!response.ok) throw new Error("Status update failed");
      fetchReports(user.token);
    } catch (caughtError) {
      setError(caughtError.message || "Could not update report status");
    }
  };

  const renderTabContent = () => {
    switch (activeTab) {
      case "History":
        return (
          <div style={styles.panel}>
            <h3 style={styles.sectionTitle}>Inspection history</h3>
            <div style={styles.tableWrap}>
              <table style={styles.table}>
                <thead>
                  <tr>
                    <th>Site</th>
                    <th>Address</th>
                    <th>Score</th>
                    <th>Severity</th>
                    <th>Detections</th>
                    <th>Repair</th>
                    <th>Date</th>
                  </tr>
                </thead>
                <tbody>
                  {history.length === 0 ? <tr><td colSpan="7" style={styles.emptyCell}>No inspections recorded yet.</td></tr> : history.map((item) => (
                    <tr key={item.id}>
                      <td><button type="button" onClick={() => viewInspection(item.id)} style={styles.linkButton}>{item.site_name}</button></td>
                      <td>{item.address || "Not provided"}</td>
                      <td>{item.score}</td>
                      <td>
                        <span style={{ ...styles.statusBadge, background: `${severityColors[item.severity] || '#64748b'}20`, color: severityColors[item.severity] || '#64748b' }}>
                          {item.severity}
                        </span>
                      </td>
                      <td>{item.detections?.length ?? 0}</td>
                      <td>{item.repair_status || "Open"}</td>
                      <td>{new Date(item.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        );
      case "Map":
        return (
          <div style={styles.panel}>
            <h3 style={styles.sectionTitle}>Saved site locations</h3>
            {history.filter(isLocated).length === 0 ? (
              <p style={styles.metaText}>No inspections with GPS coordinates yet.</p>
            ) : history.filter(isLocated).map((item) => (
              <div key={item.id} style={styles.locationCard}>
                <div><strong>{item.site_name}</strong><p style={styles.metaText}>{item.latitude}, {item.longitude}</p></div>
                <div style={styles.locationMeta}><span>{item.score}/100</span><span>{item.severity}</span><span>{item.repair_status || "Open"}</span></div>
                <a href={`https://www.openstreetmap.org/?mlat=${item.latitude}&mlon=${item.longitude}#map=16/${item.latitude}/${item.longitude}`} target="_blank" rel="noreferrer" style={styles.mapLink}>Open map</a>
              </div>
            ))}
          </div>
        );
      case "Authorities":
        return (
          <div style={styles.panel}>
            <h3 style={styles.sectionTitle}>Authority repair workflow</h3>
            {user?.role === "authority" || user?.role === "admin" ? (
              <div style={styles.reportList}>
                {reports.length === 0 ? <p style={styles.metaText}>No authority reports are waiting for review.</p> : reports.map((item) => (
                  <div key={item.id} style={styles.reportCard}>
                    <div style={styles.reportHeader}>
                      <strong>{item.site_name}</strong>
                      <span style={{ ...styles.statusBadge, background: `${severityColors[item.severity] || '#64748b'}20`, color: severityColors[item.severity] || '#64748b' }}>
                        {item.severity}
                      </span>
                    </div>
                    <p style={styles.metaText}>Status: {item.status}</p>
                    <p style={styles.metaText}>Score: {item.score}</p>
                    <div style={styles.reportActions}>
                      {['Open', 'Assigned', 'In Progress', 'Repaired', 'Verified'].map((status) => (
                        <button key={status} onClick={() => updateReportStatus(item.id, status)} style={styles.reportButton}>
                          {status}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p style={styles.metaText}>Login as an authority or admin to see repair workflow actions.</p>
            )}
          </div>
        );
      default:
        return (
          <div style={styles.panel}>
            <h3 style={styles.sectionTitle}>Operations overview</h3>
            <div style={styles.summaryGrid}>
              {dashboardStats.map((item) => <div key={item.label} style={styles.summaryCard}><div style={styles.summaryLabel}>{item.label}</div><div style={styles.summaryValue}>{item.value}</div></div>)}
            </div>
            <h3 style={styles.sectionTitle}>Inspection summary</h3>
            {result ? (
              <>
                <div style={styles.summaryGrid}>
                  {summaryCards.map((item) => (
                    <div key={item.label} style={styles.summaryCard}>
                      <div style={styles.summaryLabel}>{item.label}</div>
                      <div style={styles.summaryValue}>{item.value}</div>
                    </div>
                  ))}
                </div>

                <div className="image-grid" style={styles.imageGrid}>
                  <div style={styles.imageCard}>
                    <h4 style={styles.subheading}>Original</h4>
                    {previewUrl ? <img src={previewUrl} alt="Original upload" style={styles.resultImage} /> : null}
                  </div>
                  <div style={styles.imageCard}>
                    <h4 style={styles.subheading}>Annotated result</h4>
                    {result.annotated_image ? (
                      <img src={`${API_URL}${result.annotated_image}`} alt="Annotated detection" style={styles.resultImage} />
                    ) : null}
                  </div>
                </div>

                <div className="row-wrap" style={styles.rowWrap}>
                  <div style={styles.minorPanel}>
                    <h4 style={styles.subheading}>Detections</h4>
                    {result.detections.length === 0 ? <p>No hazards detected.</p> : Object.entries(
                      result.detections.reduce((counts, item) => {
                        counts[item.class] = (counts[item.class] || 0) + 1;
                        return counts;
                      }, {})
                    ).map(([label, count]) => (
                      <div key={label} style={styles.detectRow}>
                        <span>{label}</span>
                        <span>{count}</span>
                      </div>
                    ))}
                  </div>
                  <div style={styles.minorPanel}>
                    <h4 style={styles.subheading}>Risk factors</h4>
                    {result.risk_factors?.length ? (
                      <ul style={styles.list}>
                        {result.risk_factors.map((item) => <li key={item}>{item}</li>)}
                      </ul>
                    ) : <p style={styles.metaText}>No risk factors recorded.</p>}
                  </div>
                  <div style={styles.minorPanel}>
                    <h4 style={styles.subheading}>Recommendations</h4>
                    <ul style={styles.list}>
                      {result.recommendations.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                </div>
              </>
            ) : (
              <p style={styles.metaText}>Upload a site image to generate a fresh inspection.</p>
            )}
            {selectedInspection && <div style={styles.detailPanel}><h4 style={styles.subheading}>Selected inspection</h4><p style={styles.metaText}>{selectedInspection.site_name} | {selectedInspection.score}/100 | {selectedInspection.repair_status}</p><p style={styles.metaText}>{selectedInspection.address || "No address provided"}</p></div>}
          </div>
        );
    }
  };

  return (
    <div style={styles.page}>
      <div style={styles.shell}>
        <header style={styles.topbar}>
          <div>
            <div style={styles.eyebrow}>BuildSight-AI</div>
            <h1 style={styles.h1}>Construction Safety Dashboard</h1>
          </div>
          <div style={styles.userBox}>
            {user ? (
              <>
                <span>{user.username} ({user.role})</span>
                <button onClick={() => { localStorage.removeItem("buildsight-user"); setUser(null); }} style={styles.secondaryButton}>Logout</button>
              </>
            ) : (
              <div style={styles.authBox}>
                <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username" style={styles.input} />
                <input value={password} onChange={(e) => setPassword(e.target.value)} type="password" placeholder="Password" style={styles.input} />
                <select value={authMode} onChange={(e) => setAuthMode(e.target.value)} style={styles.select}>
                  <option value="login">Login</option>
                  <option value="register">Register</option>
                </select>
                <button onClick={handleAuth} style={styles.secondaryButton}>Go</button>
              </div>
            )}
          </div>
        </header>

        <nav style={styles.navBar}>
          {tabs.map((tab) => (
            <button key={tab} onClick={() => setActiveTab(tab)} style={{ ...styles.navButton, background: activeTab === tab ? "#0f172a" : "#f1f5f9", color: activeTab === tab ? "#fff" : "#0f172a" }}>
              {tab}
            </button>
          ))}
        </nav>

        <div className="main-grid" style={styles.mainGrid}>
          <div style={styles.leftPane}>
            <div style={styles.panel}>
              <h3 style={styles.sectionTitle}>New inspection</h3>
              <label style={styles.uploadBox}>
                <input type="file" accept="image/*" onChange={handleFileChange} style={{ display: "none" }} />
                <span>{file ? file.name : "Choose image"}</span>
              </label>

              <div className="form-grid" style={styles.formGrid}>
                <input value={siteName} onChange={(e) => setSiteName(e.target.value)} placeholder="Site name" style={styles.input} />
                <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Site address" style={styles.input} />
              </div>

              <div style={styles.locationRow}>
                <button type="button" onClick={captureLocation} style={styles.secondaryButton}>Use current location</button>
                <span style={styles.metaText}>
                  {location.latitude !== null ? `${location.latitude}, ${location.longitude}` : "GPS location optional"}
                </span>
              </div>

              <button onClick={handlePredict} disabled={loading || !file} style={{ ...styles.primaryButton, opacity: loading || !file ? 0.7 : 1, cursor: loading || !file ? "not-allowed" : "pointer" }}>
                {loading ? "Analyzing image..." : "Analyze safety"}
              </button>

              {error && <p style={styles.error}>{error}</p>}

              {previewUrl && (
                <div style={styles.previewWrap}>
                  <img src={previewUrl} alt="Selected upload" style={styles.preview} />
                </div>
              )}
            </div>
          </div>

          <div style={styles.rightPane}>
            {renderTabContent()}
          </div>
        </div>
      </div>
    </div>
  );
}

const styles = {
  page: {
    minHeight: "100vh",
    background: "linear-gradient(135deg, #f8fafc 0%, #eef4ff 100%)",
    padding: "24px",
    fontFamily: "Arial, sans-serif",
    color: "#0f172a",
  },
  shell: {
    maxWidth: "1400px",
    margin: "0 auto",
    background: "#fff",
    borderRadius: "22px",
    boxShadow: "0 20px 40px rgba(15,23,42,0.10)",
    padding: "24px",
  },
  topbar: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: "16px",
    marginBottom: "20px",
    flexWrap: "wrap",
  },
  eyebrow: {
    letterSpacing: "0.12em",
    textTransform: "uppercase",
    color: "#2563eb",
    fontSize: "12px",
    fontWeight: 700,
  },
  h1: {
    margin: "8px 0 0",
    fontSize: "clamp(2rem, 3vw, 2.7rem)",
  },
  userBox: {
    display: "flex",
    alignItems: "center",
    gap: "10px",
    flexWrap: "wrap",
  },
  authBox: {
    display: "flex",
    gap: "8px",
    alignItems: "center",
    flexWrap: "wrap",
  },
  navBar: {
    display: "flex",
    gap: "10px",
    flexWrap: "wrap",
    marginBottom: "24px",
  },
  navButton: {
    border: "1px solid #e2e8f0",
    padding: "10px 14px",
    borderRadius: "10px",
    fontWeight: 700,
    cursor: "pointer",
  },
  mainGrid: {
    display: "grid",
    gridTemplateColumns: "minmax(320px, 420px) minmax(0, 1fr)",
    gap: "24px",
  },
  leftPane: {
    display: "flex",
    flexDirection: "column",
    gap: "24px",
  },
  rightPane: {
    display: "flex",
    flexDirection: "column",
    gap: "24px",
  },
  panel: {
    background: "#f8fafc",
    border: "1px solid #e2e8f0",
    borderRadius: "18px",
    padding: "20px",
  },
  sectionTitle: {
    margin: "0 0 18px",
    fontSize: "1.4rem",
  },
  uploadBox: {
    display: "flex",
    justifyContent: "center",
    alignItems: "center",
    border: "2px dashed #cbd5e1",
    borderRadius: "12px",
    padding: "16px",
    background: "#fff",
    cursor: "pointer",
    marginBottom: "16px",
    fontWeight: 700,
  },
  formGrid: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: "10px",
    marginBottom: "16px",
  },
  input: {
    width: "100%",
    boxSizing: "border-box",
    border: "1px solid #dbe3ee",
    borderRadius: "10px",
    padding: "10px 12px",
    fontSize: "0.96rem",
  },
  select: {
    border: "1px solid #dbe3ee",
    borderRadius: "10px",
    padding: "10px 12px",
    fontSize: "0.96rem",
  },
  primaryButton: {
    width: "100%",
    padding: "12px 14px",
    border: "none",
    borderRadius: "12px",
    background: "linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%)",
    color: "#fff",
    fontWeight: 700,
    marginTop: "8px",
  },
  secondaryButton: {
    padding: "10px 12px",
    border: "1px solid #dbe3ee",
    borderRadius: "10px",
    background: "#fff",
    color: "#0f172a",
    fontWeight: 700,
    cursor: "pointer",
  },
  previewWrap: {
    marginTop: "16px",
    overflow: "hidden",
    borderRadius: "14px",
    background: "#fff",
    padding: "12px",
    border: "1px solid #e2e8f0",
  },
  preview: {
    width: "100%",
    maxHeight: "350px",
    objectFit: "contain",
    borderRadius: "12px",
  },
  summaryGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
    gap: "12px",
    marginBottom: "18px",
  },
  summaryCard: {
    background: "#fff",
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "12px 14px",
  },
  summaryLabel: {
    color: "#64748b",
    fontSize: "0.8rem",
    marginBottom: "8px",
  },
  summaryValue: {
    fontSize: "1.5rem",
    fontWeight: 700,
  },
  imageGrid: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: "12px",
    marginBottom: "18px",
  },
  imageCard: {
    background: "#fff",
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "12px",
  },
  subheading: {
    margin: "0 0 10px",
    color: "#0f172a",
  },
  resultImage: {
    width: "100%",
    borderRadius: "10px",
    maxHeight: "260px",
    objectFit: "contain",
    background: "#f8fafc",
  },
  rowWrap: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: "12px",
  },
  locationRow: {
    display: "flex",
    alignItems: "center",
    gap: "12px",
    flexWrap: "wrap",
    marginBottom: "8px",
  },
  minorPanel: {
    background: "#fff",
    padding: "12px",
    borderRadius: "12px",
    border: "1px solid #e2e8f0",
  },
  detectRow: {
    display: "flex",
    justifyContent: "space-between",
    padding: "6px 0",
    borderBottom: "1px solid #eff6ff",
  },
  list: {
    paddingLeft: "20px",
    margin: "0",
    color: "#334155",
  },
  mapControls: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr 1fr auto",
    gap: "8px",
    marginBottom: "12px",
  },
  mapFrame: {
    width: "100%",
    height: "320px",
    borderRadius: "12px",
    border: "1px solid #dbe3ee",
  },
  tableWrap: {
    overflowX: "auto",
  },
  table: {
    width: "100%",
    borderCollapse: "collapse",
  },
  emptyCell: {
    color: "#64748b",
    padding: "24px 12px",
    textAlign: "center",
  },
  statusBadge: {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    borderRadius: "999px",
    padding: "5px 10px",
    fontWeight: 700,
    fontSize: "0.8rem",
  },
  linkButton: {
    border: 0,
    padding: 0,
    background: "transparent",
    color: "#1d4ed8",
    fontWeight: 700,
    cursor: "pointer",
    textAlign: "left",
  },
  locationCard: {
    display: "grid",
    gridTemplateColumns: "minmax(160px, 1fr) auto auto",
    gap: "12px",
    alignItems: "center",
    background: "#fff",
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "12px",
    marginBottom: "10px",
  },
  locationMeta: {
    display: "flex",
    gap: "10px",
    flexWrap: "wrap",
    color: "#475569",
    fontSize: "0.85rem",
  },
  mapLink: {
    color: "#1d4ed8",
    fontWeight: 700,
    whiteSpace: "nowrap",
  },
  detailPanel: {
    marginTop: "18px",
    borderTop: "1px solid #dbe3ee",
    paddingTop: "14px",
  },
  metaText: {
    color: "#475569",
    margin: "8px 0",
  },
  reportList: {
    display: "grid",
    gap: "12px",
  },
  reportCard: {
    background: "#fff",
    border: "1px solid #e2e8f0",
    borderRadius: "12px",
    padding: "12px",
  },
  reportHeader: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: "10px",
  },
  reportActions: {
    display: "flex",
    flexWrap: "wrap",
    gap: "8px",
    marginTop: "12px",
  },
  reportButton: {
    padding: "7px 10px",
    border: "1px solid #dbe3ee",
    borderRadius: "8px",
    background: "#fff",
    cursor: "pointer",
  },
  error: {
    marginTop: "12px",
    color: "#b91c1c",
    background: "#fee2e2",
    borderRadius: "10px",
    padding: "10px 12px",
    fontWeight: 600,
  },
};

export default App;