import React from 'react';
import {
  Activity,
  Battery,
  Camera,
  CameraOff,
  Cpu,
  HardDrive,
  Monitor,
  Newspaper,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-react';

export default function SystemTelemetry({
  telemetry,
  volume,
  webcam,
  onVolumeChange,
  onMuteToggle,
  onToggleWebcam,
  onCaptureWebcam,
  onQuickPrompt,
  onRequestScreenshot,
}) {
  const cpu = telemetry?.cpu_percent ?? 0;
  const mem = telemetry?.memory_percent ?? 0;
  const disk = telemetry?.disk_percent ?? 0;
  const batt = telemetry?.battery;

  return (
    <aside className="hud-panel telemetry-column">
      <div className="panel-header">
        <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Activity size={14} /> System Telemetry
        </span>
        <span style={{ fontSize: 10, color: '#9cb6d9' }}>{telemetry?.hostname || 'LOCAL'}</span>
      </div>

      <div className="panel-scroll">
        <div className="hud-card">
          <div className="metric-row">
            <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
              <Cpu size={13} color="#00e5ff" /> CPU Load
            </span>
            <span>{cpu}%</span>
          </div>
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${Math.min(100, cpu)}%` }} />
          </div>

          <div className="metric-row">
            <span>Memory ({telemetry?.memory_used_gb ?? 0} / {telemetry?.memory_total_gb ?? 0} GB)</span>
            <span>{mem}%</span>
          </div>
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${Math.min(100, mem)}%` }} />
          </div>

          <div className="metric-row">
            <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
              <HardDrive size={13} color="#00e5ff" /> Disk C: ({telemetry?.disk_free_gb ?? 0} GB free)
            </span>
            <span>{disk}%</span>
          </div>
          <div className="progress-track" style={{ marginBottom: 4 }}>
            <div className="progress-fill" style={{ width: `${Math.min(100, disk)}%` }} />
          </div>

          {batt && (
            <div className="metric-row" style={{ marginTop: 8, marginBottom: 0 }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                <Battery size={13} color="#00f5a0" /> Battery
              </span>
              <span>
                {batt.percent}% {batt.power_plugged ? '(Charging)' : '(Discharging)'}
              </span>
            </div>
          )}
        </div>

        {/* Audio / Volume */}
        <div className="hud-card">
          <div className="metric-row">
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              {volume?.muted ? <VolumeX size={14} color="#ff3b5c" /> : <Volume2 size={14} color="#00e5ff" />}
              System Volume
            </span>
            <span>{volume?.volume ?? '--'}%</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
            <input
              type="range"
              min="0"
              max="100"
              value={volume?.volume ?? 50}
              onChange={(e) => onVolumeChange(Number(e.target.value))}
              style={{ flex: 1 }}
            />
            <button className="hud-btn" onClick={() => onMuteToggle(!volume?.muted)}>
              {volume?.muted ? 'Unmute' : 'Mute'}
            </button>
          </div>
        </div>

        {/* Permission-Gated Vision */}
        <div className="hud-card">
          <div className="metric-row" style={{ marginBottom: 8 }}>
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              {webcam?.enabled ? <Camera size={14} color="#00f5a0" /> : <CameraOff size={14} color="#7c93b8" />}
              Webcam Vision
            </span>
            <span style={{ color: webcam?.enabled ? '#00f5a0' : '#9cb6d9', fontSize: 11 }}>
              {webcam?.enabled ? 'ACTIVE' : 'DISABLED'}
            </span>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              className={`hud-btn ${webcam?.enabled ? 'danger' : 'primary'}`}
              style={{ flex: 1 }}
              onClick={onToggleWebcam}
            >
              {webcam?.enabled ? 'Disable Webcam' : 'Enable Webcam'}
            </button>
            {webcam?.enabled && (
              <button className="hud-btn primary" onClick={onCaptureWebcam}>
                Inspect Frame
              </button>
            )}
          </div>
        </div>

        {/* Quick Assistant Modules */}
        <div className="hud-card">
          <div style={{ fontSize: 11, color: '#00e5ff', letterSpacing: '0.1em', textTransform: 'uppercase', marginBottom: 8 }}>
            Assistant Modules
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
            <button className="hud-btn" onClick={() => onQuickPrompt('Daily briefing')}>
              <Sun size={13} /> Briefing
            </button>
            <button className="hud-btn" onClick={() => onQuickPrompt('Weather')}>
              <Sun size={13} /> Weather
            </button>
            <button className="hud-btn" onClick={() => onQuickPrompt('Top news')}>
              <Newspaper size={13} /> News
            </button>
            <button className="hud-btn" onClick={onRequestScreenshot}>
              <Monitor size={13} /> Screenshot
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}
