import React, { useCallback, useEffect, useState } from 'react';
import {
  AppWindow,
  Clock,
  Cpu,
  ExternalLink,
  Eye,
  FileCode2,
  FileText,
  FolderOpen,
  HardDrive,
  History,
  Lock,
  Monitor,
  Play,
  RefreshCw,
  Search,
  Settings as SettingsIcon,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';

export default function PCControlDashboard({
  telemetry,
  onTriggerConfirmation,
  onResolveConfirmation,
  onRequestScreenshot,
}) {
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(false);

  // Search & drive indexing state
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [folderHint, setFolderHint] = useState('');
  const [contentKeywords, setContentKeywords] = useState('');
  const [searchMode, setSearchMode] = useState('files'); // files | projects | recent | code
  const [searchResults, setSearchResults] = useState([]);
  const [folderItems, setFolderItems] = useState(null);
  const [selectedDrives, setSelectedDrives] = useState([]);
  const [indexProgress, setIndexProgress] = useState(null);

  // Document reading & Q&A state
  const [readingProgress, setReadingProgress] = useState('');
  const [filePreview, setFilePreview] = useState(null);
  const [docSummary, setDocSummary] = useState('');
  const [docQuestion, setDocQuestion] = useState('');
  const [docAnswer, setDocAnswer] = useState('');

  // App launcher state
  const [appInput, setAppInput] = useState('');
  const [statusBanner, setStatusBanner] = useState('');
  const [errorBanner, setErrorBanner] = useState('');

  const loadOverview = useCallback(async () => {
    try {
      const res = await fetch('/api/pc/overview');
      if (res.ok) {
        const data = await res.json();
        setOverview(data);
        setIndexProgress(data.index_progress || null);
        setSelectedDrives((prev) =>
          prev.length === 0 && data.drives ? data.drives.map((d) => d.drive) : prev
        );
      }
    } catch {
      // ignore transient offline
    }
  }, []);

  useEffect(() => {
    loadOverview();
    const t = setInterval(loadOverview, 5000);
    return () => clearInterval(t);
  }, [loadOverview]);

  const toggleDriveSelection = (drive) => {
    setSelectedDrives((prev) =>
      prev.includes(drive) ? prev.filter((d) => d !== drive) : [...prev, drive]
    );
  };

  const handleRefreshIndex = async () => {
    setLoading(true);
    setErrorBanner('');
    setStatusBanner('Scanning selected drives...');
    const poll = setInterval(async () => {
      try {
        const pr = await fetch('/api/pc/index/progress');
        if (pr.ok) setIndexProgress(await pr.json());
      } catch {}
    }, 600);

    try {
      const res = await fetch('/api/pc/index/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ drives: selectedDrives.length ? selectedDrives : null }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Indexing failed');
      setIndexProgress(data.progress || null);
      setStatusBanner(`Indexed ${data.indexed_count ?? 0} entries across ${data.roots?.length ?? 0} root(s).`);
      loadOverview();
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      clearInterval(poll);
      setLoading(false);
    }
  };

  const handleSearch = async (e) => {
    e?.preventDefault();
    setLoading(true);
    setErrorBanner('');
    setFolderItems(null);
    try {
      if (searchMode === 'projects') {
        const res = await fetch('/api/pc/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query }),
        });
        const data = await res.json();
        setSearchResults(
          (data.projects || []).map((p) => ({
            ...p,
            is_dir: true,
            category: 'project',
          }))
        );
        setStatusBanner(`Found ${data.count ?? 0} project(s).`);
      } else if (searchMode === 'code') {
        const res = await fetch('/api/pc/code/search', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ symbol: query, folder_hint: folderHint || null }),
        });
        const data = await res.json();
        setSearchResults(
          (data.matches || []).map((m) => ({
            ...m,
            is_dir: false,
            category: 'code',
            snippet: `Line ${m.line}: ${m.snippet}`,
          }))
        );
        setStatusBanner(`Found ${data.count ?? 0} code match(es) for '${query}'.`);
      } else if (searchMode === 'recent') {
        const params = new URLSearchParams({ days: '14' });
        if (category) params.set('category', category);
        const res = await fetch(`/api/pc/recent?${params.toString()}`);
        const data = await res.json();
        setSearchResults(data.files || []);
        setStatusBanner(`Found ${data.files?.length ?? 0} recently modified file(s).`);
      } else {
        const res = await fetch('/api/pc/search', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            query,
            category: category || null,
            folder_hint: folderHint || null,
            content_keywords: contentKeywords || null,
            limit: 30,
          }),
        });
        const data = await res.json();
        setSearchResults(data.results || []);
        setStatusBanner(
          data.ambiguous
            ? `Found ${data.count} matches (multiple candidates — select exact path below).`
            : `Found ${data.count ?? 0} match(es).`
        );
      }
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleBrowseFolder = async (path) => {
    setLoading(true);
    setErrorBanner('');
    try {
      const res = await fetch(`/api/pc/folder?path=${encodeURIComponent(path)}`);
      const data = await res.json();
      if (data.ok) {
        setFolderItems(data);
        setStatusBanner(`Browsing ${data.path} (${data.count} items)`);
      } else {
        setErrorBanner(data.message || data.detail || 'Could not browse folder.');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleOpenItem = async (path, appName = null) => {
    setErrorBanner('');
    const res = await fetch('/api/pc/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, app_name: appName }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      setErrorBanner(data.detail || data.message || 'Unable to open item.');
    } else {
      setStatusBanner(data.message);
    }
    loadOverview();
  };

  const handleReadPreview = async (path) => {
    setErrorBanner('');
    setReadingProgress(`Reading ${path}...`);
    setDocSummary('');
    setDocAnswer('');
    try {
      const res = await fetch(`/api/pc/file/read?path=${encodeURIComponent(path)}`);
      const data = await res.json();
      if (res.ok && data.ok) {
        setFilePreview(data);
        setReadingProgress(`Read ${data.name} (${data.reader}${data.pages ? `, ${data.pages} pages` : ''})`);
      } else {
        setErrorBanner(data.detail || data.message || 'Unable to read file.');
        setReadingProgress('');
      }
    } catch (err) {
      setErrorBanner(err.message);
      setReadingProgress('');
    }
  };

  const handleSummarizeFile = async (path) => {
    setReadingProgress(`Summarizing ${path}...`);
    const res = await fetch('/api/pc/file/summarize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    setReadingProgress('');
    if (res.ok && data.ok) {
      setFilePreview(data.file);
      setDocSummary(data.summary);
    } else {
      setErrorBanner(data.detail || data.summary || 'Unable to summarize document.');
    }
  };

  const handleExplainCode = async (path) => {
    setReadingProgress(`Analyzing code ${path}...`);
    const res = await fetch('/api/pc/file/explain', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    setReadingProgress('');
    if (res.ok && data.ok) {
      setFilePreview(data.file);
      setDocSummary(data.explanation);
    } else {
      setErrorBanner(data.detail || 'Unable to explain code.');
    }
  };

  const handleAskDocument = async (e) => {
    e.preventDefault();
    if (!filePreview?.path || !docQuestion.trim()) return;
    setReadingProgress('Searching extracted document content...');
    const res = await fetch('/api/pc/file/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: filePreview.path, question: docQuestion.trim() }),
    });
    const data = await res.json();
    setReadingProgress('');
    setDocAnswer(data.answer || data.detail || 'No answer extracted.');
  };

  const handleLaunchApp = async (e) => {
    e.preventDefault();
    if (!appInput.trim()) return;
    setErrorBanner('');
    const res = await fetch('/api/pc/apps/launch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app_name: appInput.trim() }),
    });
    const data = await res.json();
    if (data.requires_confirmation && data.confirmation) {
      onTriggerConfirmation(data.confirmation);
    } else if (data.ok) {
      setStatusBanner(data.message);
    } else {
      setErrorBanner(data.message || 'Launch failed.');
    }
    setAppInput('');
    loadOverview();
  };

  const handleSwitchApp = async (name) => {
    const res = await fetch('/api/pc/apps/switch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app_name: name }),
    });
    const data = await res.json();
    if (data.ok) setStatusBanner(data.message);
    else setErrorBanner(data.message || '');
    loadOverview();
  };

  const handleCloseApp = async (name) => {
    const res = await fetch('/api/pc/apps/close', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app_name: name }),
    });
    const data = await res.json();
    if (data.requires_confirmation && data.confirmation) {
      onTriggerConfirmation(data.confirmation);
    } else {
      setStatusBanner(data.message || '');
    }
  };

  const handleUtility = async (util) => {
    const res = await fetch(`/api/pc/utility/${encodeURIComponent(util)}`, { method: 'POST' });
    const data = await res.json();
    setStatusBanner(data.message || '');
    loadOverview();
  };

  const handlePower = async (action) => {
    const res = await fetch(`/api/pc/power/${action}`, { method: 'POST' });
    const data = await res.json();
    if (data.requires_confirmation && data.confirmation) {
      onTriggerConfirmation(data.confirmation);
    }
  };

  const drives = overview?.drives || [];
  const runningApps = overview?.running_apps || [];
  const recentlyAccessed = overview?.recently_accessed || [];
  const recentActions = overview?.recent_actions || [];
  const pendingConfirmations = overview?.pending_confirmations || [];
  const sys = overview?.telemetry || telemetry;
  const idxStats = overview?.index_stats;

  const displayedList = folderItems ? folderItems.items : searchResults;

  return (
    <div className="pc-dashboard">
      {/* Top Status & Read-Only Guard Strip */}
      <div className="pc-topbar hud-panel">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#00e5ff', fontFamily: 'var(--font-display)', fontSize: 12, letterSpacing: '0.1em' }}>
            <Cpu size={15} /> {sys?.hostname || 'WINDOWS PC'} • CPU {sys?.cpu_percent ?? '--'}% • RAM {sys?.memory_percent ?? '--'}% ({sys?.memory_used_gb ?? 0}/{sys?.memory_total_gb ?? 0} GB)
          </div>

          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              padding: '3px 9px',
              borderRadius: 999,
              fontSize: 10.5,
              fontFamily: 'var(--font-mono)',
              background: 'rgba(0, 245, 160, 0.14)',
              border: '1px solid rgba(0, 245, 160, 0.5)',
              color: '#00f5a0',
            }}
          >
            <ShieldCheck size={12} /> READ-ONLY ACCESS ENFORCED
          </span>

          {idxStats && (
            <span style={{ fontSize: 11, color: '#9cb6d9', fontFamily: 'var(--font-mono)' }}>
              Index: {idxStats.total_entries} entries • {idxStats.project_count} projects
            </span>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="hud-btn" onClick={() => handleUtility('file explorer')}>
            <FolderOpen size={13} /> Explorer
          </button>
          <button className="hud-btn" onClick={() => handleUtility('task manager')}>
            <AppWindow size={13} /> Task Manager
          </button>
          <button className="hud-btn" onClick={() => handleUtility('settings')}>
            <SettingsIcon size={13} /> Settings
          </button>
          <button className="hud-btn" onClick={onRequestScreenshot}>
            <Monitor size={13} /> Screenshot
          </button>
          <button className="hud-btn danger" onClick={() => handlePower('lock')}>
            <Lock size={13} /> Lock PC
          </button>
        </div>
      </div>

      {(statusBanner || errorBanner || readingProgress || indexProgress?.running) && (
        <div
          className="hud-panel"
          style={{
            padding: '7px 14px',
            flexDirection: 'row',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            borderColor: errorBanner ? '#ff3b5c' : undefined,
          }}
        >
          <div style={{ fontSize: 12, color: errorBanner ? '#ff9eb0' : '#00f5a0' }}>
            {errorBanner || readingProgress || statusBanner}
          </div>
          {indexProgress?.running && (
            <div style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: '#00e5ff' }}>
              Indexing: {indexProgress.scanned} files ({indexProgress.percent_estimate}%) — {indexProgress.current_root}
            </div>
          )}
        </div>
      )}

      <div className="pc-grid">
        {/* Left Column: Connected Drives + Drive Indexing Selector + Recently Accessed */}
        <section className="hud-panel">
          <div className="panel-header">
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <HardDrive size={14} /> Drives & Index Scope
            </span>
          </div>
          <div className="panel-scroll">
            {drives.map((d) => (
              <div key={d.drive} className="hud-card">
                <div className="metric-row">
                  <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      checked={selectedDrives.includes(d.drive)}
                      onChange={() => toggleDriveSelection(d.drive)}
                    />
                    <strong>{d.drive} ({d.label})</strong>
                  </label>
                  <span style={{ fontSize: 11, color: '#9cb6d9' }}>{d.fstype}</span>
                </div>
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${Math.min(100, d.percent_used)}%` }} />
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11, color: '#9cb6d9' }}>
                  <span>{d.free_gb} GB free / {d.total_gb} GB</span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button className="hud-btn" style={{ padding: '3px 8px', fontSize: 11 }} onClick={() => handleBrowseFolder(d.mountpoint)}>
                      Browse
                    </button>
                    <button className="hud-btn" style={{ padding: '3px 8px', fontSize: 11 }} onClick={() => handleOpenItem(d.mountpoint)}>
                      Explorer
                    </button>
                  </div>
                </div>
              </div>
            ))}

            <div className="hud-card">
              <div style={{ fontSize: 11, color: '#00e5ff', marginBottom: 6, textTransform: 'uppercase' }}>
                Quick Folders
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {['desktop', 'documents', 'downloads', 'saty'].map((f) => (
                  <button key={f} className="chip" onClick={() => handleBrowseFolder(f)}>
                    {f}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ fontSize: 11, color: '#00e5ff', margin: '10px 0 6px', textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: 6 }}>
              <Clock size={12} /> Recently Accessed Files
            </div>
            {recentlyAccessed.length === 0 ? (
              <div style={{ fontSize: 12, color: '#7c93b8' }}>No files accessed via SATY yet.</div>
            ) : (
              recentlyAccessed.map((f, i) => (
                <div key={`${f.path}-${i}`} className="hud-card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 12, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.name}</div>
                    <div style={{ fontSize: 10, color: '#7c93b8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.path}</div>
                  </div>
                  <button className="hud-btn" style={{ padding: '4px 7px' }} onClick={() => handleOpenItem(f.path)} title="Open">
                    <ExternalLink size={12} />
                  </button>
                </div>
              ))
            )}

            {pendingConfirmations.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <div style={{ fontSize: 11, color: '#ffb020', marginBottom: 6, textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: 6 }}>
                  <ShieldAlert size={13} /> Pending Confirmations ({pendingConfirmations.length})
                </div>
                {pendingConfirmations.map((c) => (
                  <div key={c.confirmation_id} className="hud-card" style={{ borderColor: '#ffb020' }}>
                    <div style={{ fontSize: 12, marginBottom: 8 }}>{c.description}</div>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button className="hud-btn primary" style={{ flex: 1 }} onClick={() => onResolveConfirmation(c.confirmation_id, true)}>
                        Approve
                      </button>
                      <button className="hud-btn danger" style={{ flex: 1 }} onClick={() => onResolveConfirmation(c.confirmation_id, false)}>
                        Deny
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Center Column: Read-Only Indexed File & Document Intelligence */}
        <section className="hud-panel">
          <div className="panel-header">
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Search size={14} /> Read-Only File & Document Intelligence
            </span>
            <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={handleRefreshIndex} disabled={loading}>
              <RefreshCw size={12} /> {loading ? 'Indexing...' : 'Reindex Selected Drives'}
            </button>
          </div>

          <div style={{ padding: '10px 12px', borderBottom: '1px solid rgba(0,229,255,0.14)' }}>
            <form onSubmit={handleSearch} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', gap: 8 }}>
                <select className="hud-select" style={{ width: 140 }} value={searchMode} onChange={(e) => setSearchMode(e.target.value)}>
                  <option value="files">Search Files</option>
                  <option value="projects">Find Projects</option>
                  <option value="code">Code Symbol</option>
                  <option value="recent">Recent Modified</option>
                </select>
                <input
                  className="hud-input"
                  placeholder={
                    searchMode === 'projects'
                      ? 'Project name or description (e.g. PackWise, TRACE-X)...'
                      : searchMode === 'code'
                        ? 'Function or symbol name (e.g. heapify)...'
                        : 'Search files, folders, or fuzzy names...'
                  }
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <button type="submit" className="hud-btn primary" disabled={loading}>
                  <Search size={14} /> Search
                </button>
              </div>

              {(searchMode === 'files' || searchMode === 'recent' || searchMode === 'code') && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
                  <select className="hud-select" value={category} onChange={(e) => setCategory(e.target.value)}>
                    <option value="">All Categories</option>
                    <option value="pdf">PDF</option>
                    <option value="document">Documents</option>
                    <option value="presentation">PowerPoint</option>
                    <option value="spreadsheet">Excel / CSV</option>
                    <option value="code">Source Code</option>
                    <option value="image">Images</option>
                  </select>
                  <input
                    className="hud-input"
                    placeholder="Folder hint (e.g. college, ADS)"
                    value={folderHint}
                    onChange={(e) => setFolderHint(e.target.value)}
                  />
                  <input
                    className="hud-input"
                    placeholder="Document text keywords..."
                    value={contentKeywords}
                    onChange={(e) => setContentKeywords(e.target.value)}
                  />
                </div>
              )}
            </form>
          </div>

          <div className="panel-scroll">
            {folderItems && (
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <span style={{ fontSize: 12, color: '#00e5ff', fontFamily: 'var(--font-mono)' }}>{folderItems.path}</span>
                <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => setFolderItems(null)}>
                  Back to Search
                </button>
              </div>
            )}

            {displayedList.length === 0 ? (
              <div style={{ textAlign: 'center', color: '#7c93b8', fontSize: 13, marginTop: 28 }}>
                Search files, find projects, search code symbols, or browse any connected drive on the left.
              </div>
            ) : (
              displayedList.map((item, idx) => (
                <div key={`${item.path}-${idx}`} className="hud-card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span style={{ fontSize: 13, fontWeight: 600, color: item.is_dir ? '#00e5ff' : '#e6f4ff' }}>
                        {item.name}
                      </span>
                      <span style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'rgba(0,229,255,0.12)', color: '#9cb6d9' }}>
                        {item.category || (item.is_dir ? 'folder' : 'file')}
                      </span>
                    </div>
                    <div style={{ fontSize: 11, color: '#7c93b8', fontFamily: 'var(--font-mono)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {item.path}
                    </div>
                    {item.snippet && (
                      <div style={{ fontSize: 11, color: '#00f5a0', marginTop: 3 }}>{item.snippet}</div>
                    )}
                  </div>

                  <div style={{ display: 'flex', gap: 5 }}>
                    {item.is_dir ? (
                      <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => handleBrowseFolder(item.path)}>
                        Browse
                      </button>
                    ) : (
                      <>
                        <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => handleReadPreview(item.path)} title="Read content">
                          <Eye size={12} />
                        </button>
                        <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => handleSummarizeFile(item.path)} title="Summarize document">
                          <FileText size={12} />
                        </button>
                        {item.category === 'code' && (
                          <button className="hud-btn" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => handleExplainCode(item.path)} title="Explain code">
                            <FileCode2 size={12} />
                          </button>
                        )}
                      </>
                    )}
                    <button className="hud-btn primary" style={{ padding: '4px 8px', fontSize: 11 }} onClick={() => handleOpenItem(item.path)}>
                      Open
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Right Column: Running Apps + App Launcher + Recent Actions */}
        <section className="hud-panel">
          <div className="panel-header">
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <AppWindow size={14} /> Applications & Action Log
            </span>
          </div>
          <div className="panel-scroll">
            <form onSubmit={handleLaunchApp} className="hud-card" style={{ display: 'flex', gap: 6 }}>
              <input
                className="hud-input"
                placeholder="Open app (WhatsApp, Chrome, VS Code, Spotify)..."
                value={appInput}
                onChange={(e) => setAppInput(e.target.value)}
              />
              <button type="submit" className="hud-btn primary">
                <Play size={13} />
              </button>
            </form>

            <div style={{ fontSize: 11, color: '#00e5ff', margin: '8px 0 6px', textTransform: 'uppercase' }}>
              Running Applications ({runningApps.length})
            </div>
            {runningApps.slice(0, 12).map((app) => (
              <div key={app.process_name} className="hud-card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontSize: 12.5, fontWeight: 500 }}>{app.name}</div>
                  <div style={{ fontSize: 10.5, color: '#7c93b8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {app.memory_mb} MB {app.window_titles?.[0] ? `• ${app.window_titles[0]}` : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 4 }}>
                  {app.hwnds?.length > 0 && (
                    <button className="hud-btn" style={{ padding: '4px 7px', fontSize: 11 }} onClick={() => handleSwitchApp(app.name)} title="Switch to window">
                      Focus
                    </button>
                  )}
                  <button className="hud-btn danger" style={{ padding: '4px 7px', fontSize: 11 }} onClick={() => handleCloseApp(app.name)} title="Close (confirmed)">
                    <XCircle size={12} />
                  </button>
                </div>
              </div>
            ))}

            <div style={{ fontSize: 11, color: '#00e5ff', margin: '12px 0 6px', textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: 6 }}>
              <History size={12} /> Recent Automation Actions
            </div>
            {recentActions.length === 0 ? (
              <div style={{ fontSize: 12, color: '#7c93b8' }}>No automation actions recorded yet.</div>
            ) : (
              recentActions.slice(0, 12).map((act, idx) => (
                <div key={`${act.timestamp}-${idx}`} className="hud-card" style={{ padding: '7px 10px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
                    <strong style={{ color: act.status === 'error' || act.status === 'blocked' ? '#ff3b5c' : '#00f5a0' }}>
                      {act.action}
                    </strong>
                    <span style={{ color: '#7c93b8' }}>{new Date(act.timestamp).toLocaleTimeString()}</span>
                  </div>
                  <div style={{ fontSize: 11.5, color: '#e6f4ff', marginTop: 2 }}>{act.message}</div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      {/* Read-Only Document Content, Summary & Q&A Modal */}
      {filePreview && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal-card" style={{ maxWidth: 760 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <h3 className="modal-title" style={{ margin: 0 }}>{filePreview.name}</h3>
              <button className="hud-btn" onClick={() => setFilePreview(null)}>Close</button>
            </div>
            <div style={{ fontSize: 11, color: '#9cb6d9', fontFamily: 'var(--font-mono)', marginBottom: 8 }}>
              {filePreview.path} • Reader: {filePreview.reader || 'text'}
            </div>

            {filePreview.ocr_required && (
              <div className="hud-card" style={{ borderColor: '#ffb020', color: '#ffd98a', fontSize: 12.5 }}>
                {filePreview.message}
              </div>
            )}

            {docSummary && (
              <div className="hud-card" style={{ borderColor: '#00e5ff', fontSize: 12.5, whiteSpace: 'pre-wrap' }}>
                {docSummary}
              </div>
            )}

            <pre
              style={{
                background: '#020612',
                border: '1px solid var(--border-hud)',
                borderRadius: 8,
                padding: 12,
                maxHeight: '40vh',
                overflow: 'auto',
                fontSize: 12,
                whiteSpace: 'pre-wrap',
                color: '#e6f4ff',
              }}
            >
              {filePreview.content || '(No selectable text extracted)'}
            </pre>

            <form onSubmit={handleAskDocument} style={{ display: 'flex', gap: 8, marginTop: 10 }}>
              <input
                className="hud-input"
                placeholder="Ask a question about this file's contents..."
                value={docQuestion}
                onChange={(e) => setDocQuestion(e.target.value)}
              />
              <button type="submit" className="hud-btn primary">Ask File</button>
            </form>
            {docAnswer && (
              <div className="hud-card" style={{ marginTop: 8, fontSize: 12.5, whiteSpace: 'pre-wrap' }}>
                {docAnswer}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
