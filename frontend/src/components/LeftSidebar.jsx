import React, { useState } from 'react';
import { Brain, CalendarClock, MessageSquare, Plus, Trash2, CheckCircle2 } from 'lucide-react';

export default function LeftSidebar({
  conversations,
  activeConvId,
  memories,
  reminders,
  onSelectConversation,
  onNewConversation,
  onDeleteConversation,
  onAddMemory,
  onDeleteMemory,
  onAddReminder,
  onToggleReminder,
  onDeleteReminder,
}) {
  const [tab, setTab] = useState('history');
  const [memKey, setMemKey] = useState('');
  const [memVal, setMemVal] = useState('');
  const [remTitle, setRemTitle] = useState('');

  const submitMemory = (e) => {
    e.preventDefault();
    if (!memKey.trim() || !memVal.trim()) return;
    onAddMemory({ key: memKey.trim(), value: memVal.trim(), category: 'preference' });
    setMemKey('');
    setMemVal('');
  };

  const submitReminder = (e) => {
    e.preventDefault();
    if (!remTitle.trim()) return;
    onAddReminder({ title: remTitle.trim() });
    setRemTitle('');
  };

  return (
    <aside className="hud-panel sidebar-column">
      <div className="tab-bar">
        <button className={`tab-btn ${tab === 'history' ? 'active' : ''}`} onClick={() => setTab('history')}>
          <MessageSquare size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
          Sessions
        </button>
        <button className={`tab-btn ${tab === 'memory' ? 'active' : ''}`} onClick={() => setTab('memory')}>
          <Brain size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
          Memory
        </button>
        <button className={`tab-btn ${tab === 'tasks' ? 'active' : ''}`} onClick={() => setTab('tasks')}>
          <CalendarClock size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
          Tasks
        </button>
      </div>

      <div className="panel-scroll">
        {tab === 'history' && (
          <>
            <button
              className="hud-btn primary"
              style={{ width: '100%', marginBottom: 10 }}
              onClick={onNewConversation}
            >
              <Plus size={14} /> New Session
            </button>

            {conversations.length === 0 ? (
              <div style={{ fontSize: 12, color: '#7c93b8', textAlign: 'center', marginTop: 18 }}>
                No saved conversations yet.
              </div>
            ) : (
              conversations.map((c) => (
                <div
                  key={c.id}
                  className="hud-card"
                  style={{
                    cursor: 'pointer',
                    borderColor: c.id === activeConvId ? '#00e5ff' : undefined,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                  }}
                  onClick={() => onSelectConversation(c.id)}
                >
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        fontSize: 12.5,
                        fontWeight: 500,
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {c.title}
                    </div>
                    <div style={{ fontSize: 10.5, color: '#7c93b8' }}>
                      {c.message_count ?? 0} messages
                    </div>
                  </div>
                  <button
                    className="hud-btn"
                    style={{ padding: '4px 6px' }}
                    title="Delete session"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteConversation(c.id);
                    }}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))
            )}
          </>
        )}

        {tab === 'memory' && (
          <>
            <form onSubmit={submitMemory} className="hud-card">
              <div style={{ fontSize: 11, color: '#00e5ff', marginBottom: 6 }}>Store Approved Memory</div>
              <input
                className="hud-input"
                placeholder="Key (e.g. Favorite Editor)"
                value={memKey}
                onChange={(e) => setMemKey(e.target.value)}
                style={{ marginBottom: 6 }}
              />
              <input
                className="hud-input"
                placeholder="Value (e.g. VS Code)"
                value={memVal}
                onChange={(e) => setMemVal(e.target.value)}
                style={{ marginBottom: 6 }}
              />
              <button type="submit" className="hud-btn primary" style={{ width: '100%' }}>
                <Plus size={13} /> Save Memory
              </button>
            </form>

            {memories.length === 0 ? (
              <div style={{ fontSize: 12, color: '#7c93b8', textAlign: 'center', marginTop: 12 }}>
                No persistent memories stored.
              </div>
            ) : (
              memories.map((m) => (
                <div key={m.id} className="hud-card" style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 11, color: '#00e5ff', fontFamily: 'var(--font-mono)' }}>
                      [{m.category}] {m.key}
                    </div>
                    <div style={{ fontSize: 12.5, marginTop: 2, wordBreak: 'break-word' }}>{m.value}</div>
                  </div>
                  <button
                    className="hud-btn"
                    style={{ padding: '4px 6px', alignSelf: 'flex-start' }}
                    onClick={() => onDeleteMemory(m.id)}
                    title="Delete memory"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))
            )}
          </>
        )}

        {tab === 'tasks' && (
          <>
            <form onSubmit={submitReminder} className="hud-card">
              <div style={{ fontSize: 11, color: '#00e5ff', marginBottom: 6 }}>Quick Reminder</div>
              <div style={{ display: 'flex', gap: 6 }}>
                <input
                  className="hud-input"
                  placeholder="Remind me to..."
                  value={remTitle}
                  onChange={(e) => setRemTitle(e.target.value)}
                />
                <button type="submit" className="hud-btn primary">
                  <Plus size={14} />
                </button>
              </div>
            </form>

            {reminders.length === 0 ? (
              <div style={{ fontSize: 12, color: '#7c93b8', textAlign: 'center', marginTop: 12 }}>
                No pending reminders.
              </div>
            ) : (
              reminders.map((r) => (
                <div
                  key={r.id}
                  className="hud-card"
                  style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}
                >
                  <button
                    className="hud-btn"
                    style={{ padding: '4px 6px' }}
                    onClick={() => onToggleReminder(r.id, !r.completed)}
                    title="Toggle complete"
                  >
                    <CheckCircle2 size={13} color={r.completed ? '#00f5a0' : '#7c93b8'} />
                  </button>
                  <div
                    style={{
                      flex: 1,
                      fontSize: 12.5,
                      textDecoration: r.completed ? 'line-through' : 'none',
                      color: r.completed ? '#7c93b8' : '#e6f4ff',
                    }}
                  >
                    {r.title}
                  </div>
                  <button
                    className="hud-btn"
                    style={{ padding: '4px 6px' }}
                    onClick={() => onDeleteReminder(r.id)}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))
            )}
          </>
        )}
      </div>
    </aside>
  );
}
