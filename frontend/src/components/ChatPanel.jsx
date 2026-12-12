import React, { useEffect, useRef, useState } from 'react';
import { ImagePlus, Mic, MicOff, Radio, Send, Square, Volume2, AlertTriangle } from 'lucide-react';

export default function ChatPanel({
  messages,
  streamingText,
  assistantState,
  continuousListening,
  pushToTalkActive,
  voiceOutputEnabled,
  micStatus,
  micError,
  recognizedCommand,
  microphones,
  selectedMicId,
  onSelectMic,
  onSendMessage,
  onUploadImage,
  onToggleContinuousListening,
  onPushToTalkStart,
  onPushToTalkEnd,
  onStopSpeaking,
  onToggleVoiceOutput,
}) {
  const [input, setInput] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const endRef = useRef(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streamingText]);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (selectedFile) {
      onSendMessage && onUploadImage(selectedFile, input.trim() || 'Describe what you see in this image.');
      setSelectedFile(null);
      setInput('');
      return;
    }
    if (!input.trim()) return;
    onSendMessage(input.trim());
    setInput('');
  };

  const quickPrompts = [
    'Hey SATY, good morning',
    'Open WhatsApp',
    'Open Chrome',
    'Tell me how much RAM is being used',
    'List my drives',
  ];

  return (
    <section className="hud-panel chat-panel">
      <div className="panel-header" style={{ flexWrap: 'wrap', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span>Neural Dialogue Interface</span>
          <span
            style={{
              fontSize: 10,
              fontFamily: 'var(--font-mono)',
              padding: '2px 7px',
              borderRadius: 999,
              border: '1px solid rgba(0,229,255,0.28)',
              color: micStatus === 'error' ? '#ff3b5c' : micStatus === 'listening' ? '#00f5a0' : '#9cb6d9',
            }}
          >
            MIC: {micStatus.toUpperCase()}
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {microphones?.length > 0 && (
            <select
              className="hud-select"
              style={{ width: 155, padding: '3px 6px', fontSize: 11 }}
              value={selectedMicId}
              onChange={(e) => onSelectMic(e.target.value)}
              title="Select microphone device"
            >
              <option value="">Default Microphone</option>
              {microphones.map((m) => (
                <option key={m.deviceId} value={m.deviceId}>
                  {m.label}
                </option>
              ))}
            </select>
          )}

          <button
            className={`hud-btn ${voiceOutputEnabled ? 'active' : ''}`}
            style={{ padding: '4px 8px', fontSize: 11 }}
            onClick={onToggleVoiceOutput}
            title="Toggle SATY spoken voice responses"
          >
            <Volume2 size={12} /> {voiceOutputEnabled ? 'Voice On' : 'Muted'}
          </button>
          {(assistantState === 'speaking' || assistantState === 'processing') && (
            <button
              className="hud-btn danger"
              style={{ padding: '4px 8px', fontSize: 11 }}
              onClick={onStopSpeaking}
            >
              <Square size={11} /> Stop
            </button>
          )}
        </div>
      </div>

      {(recognizedCommand || micError) && (
        <div
          style={{
            padding: '6px 12px',
            borderBottom: '1px solid rgba(0,229,255,0.14)',
            fontSize: 11.5,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 10,
            background: micError ? 'rgba(255,59,92,0.1)' : 'rgba(0,229,255,0.06)',
          }}
        >
          {micError ? (
            <span style={{ color: '#ff9eb0', display: 'flex', alignItems: 'center', gap: 6 }}>
              <AlertTriangle size={13} color="#ff3b5c" /> {micError}
            </span>
          ) : (
            <span style={{ color: '#00f5a0', fontFamily: 'var(--font-mono)' }}>
              RECOGNIZED VOICE: "{recognizedCommand}"
            </span>
          )}
        </div>
      )}

      <div className="chat-messages">
        {messages.length === 0 && !streamingText && (
          <div style={{ textAlign: 'center', marginTop: 24, color: '#9cb6d9', fontSize: 13 }}>
            Say <strong style={{ color: '#00e5ff' }}>"Hey SATY, open WhatsApp"</strong>, hold Push-to-Talk, or type a command below.
          </div>
        )}

        {messages.map((m, idx) => (
          <div key={m.id || idx} className={`msg-bubble ${m.role}`}>
            <div className="msg-role">{m.role === 'user' ? 'Satyansh' : 'SATY'}</div>
            <div>{m.content}</div>
          </div>
        ))}

        {streamingText && (
          <div className="msg-bubble assistant">
            <div className="msg-role">SATY (Streaming)</div>
            <div>{streamingText}</div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="chat-composer">
        <div className="quick-chips">
          {quickPrompts.map((p) => (
            <button key={p} type="button" className="chip" onClick={() => onSendMessage(p)}>
              {p}
            </button>
          ))}
        </div>

        {selectedFile && (
          <div
            className="hud-card"
            style={{
              marginBottom: 0,
              padding: '6px 10px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              fontSize: 12,
            }}
          >
            <span>Attached image: {selectedFile.name}</span>
            <button className="hud-btn" onClick={() => setSelectedFile(null)}>
              Remove
            </button>
          </div>
        )}

        <form onSubmit={handleSubmit} className="composer-row">
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            style={{ display: 'none' }}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) setSelectedFile(file);
              e.target.value = '';
            }}
          />

          <button
            type="button"
            className="hud-btn"
            onClick={() => fileInputRef.current?.click()}
            title="Upload image for SATY Vision analysis"
          >
            <ImagePlus size={15} />
          </button>

          <button
            type="button"
            className={`hud-btn ${continuousListening ? 'active' : ''}`}
            onClick={onToggleContinuousListening}
            title="Toggle continuous 'Hey SATY' wake-word listening"
          >
            {continuousListening ? <Radio size={15} /> : <MicOff size={15} />}
            <span className="hide-sm">{continuousListening ? 'Wake Live' : 'Wake Off'}</span>
          </button>

          <button
            type="button"
            className={`hud-btn ${pushToTalkActive ? 'active' : 'primary'}`}
            onMouseDown={onPushToTalkStart}
            onMouseUp={onPushToTalkEnd}
            onMouseLeave={() => pushToTalkActive && onPushToTalkEnd()}
            onTouchStart={onPushToTalkStart}
            onTouchEnd={onPushToTalkEnd}
            title="Hold to speak (Push-to-Talk with WAV recording fallback)"
          >
            <Mic size={15} />
            <span>{pushToTalkActive ? 'Recording...' : 'Hold PTT'}</span>
          </button>

          <input
            className="hud-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={selectedFile ? 'Ask SATY about this image...' : 'Command SATY (e.g. Open WhatsApp, Find PackWise)...'}
          />

          <button type="submit" className="hud-btn primary">
            <Send size={15} />
          </button>
        </form>
      </div>
    </section>
  );
}
