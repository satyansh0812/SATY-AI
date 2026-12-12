import React, { useEffect, useState } from 'react';
import { X, Save, ShieldCheck } from 'lucide-react';

export default function SettingsModal({ open, settings, voices, onClose, onSave }) {
  const [form, setForm] = useState({
    llm_provider: 'openai',
    llm_model: 'gpt-4o-mini',
    llm_base_url: '',
    llm_temperature: 0.6,
    tts_voice: 'en-GB-RyanNeural',
    tts_rate: '+0%',
    saty_wake_word: 'hey saty',
    weather_city: 'New Delhi',
  });

  useEffect(() => {
    if (settings) {
      setForm({
        llm_provider: settings.llm_provider || 'openai',
        llm_model: settings.llm_model || 'gpt-4o-mini',
        llm_base_url: settings.llm_base_url || '',
        llm_temperature: settings.llm_temperature ?? 0.6,
        tts_voice: settings.tts_voice || 'en-GB-RyanNeural',
        tts_rate: settings.tts_rate || '+0%',
        saty_wake_word: settings.saty_wake_word || 'hey saty',
        weather_city: settings.weather_city || 'New Delhi',
      });
    }
  }, [settings, open]);

  if (!open) return null;

  const handleSubmit = (e) => {
    e.preventDefault();
    onSave({
      ...form,
      llm_temperature: Number(form.llm_temperature),
    });
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <h3 className="modal-title" style={{ margin: 0 }}>SATY Core Configuration</h3>
          <button className="hud-btn" onClick={onClose} aria-label="Close settings">
            <X size={14} />
          </button>
        </div>

        <div className="hud-card" style={{ fontSize: 12, marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#00f5a0', marginBottom: 4 }}>
            <ShieldCheck size={14} />
            API Key Status: {settings?.api_key_configured ? 'Configured in .env (Hidden)' : 'Not configured in .env'}
          </div>
          <div style={{ color: '#9cb6d9' }}>
            For security, API keys and email passwords live only in <code>C:\SATY\.env</code> and are never sent to the browser.
          </div>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="form-field">
            <label>AI Provider</label>
            <select
              className="hud-select"
              value={form.llm_provider}
              onChange={(e) => setForm({ ...form, llm_provider: e.target.value })}
            >
              <option value="openai">OpenAI</option>
              <option value="anthropic">Anthropic (Claude)</option>
              <option value="gemini">Google Gemini</option>
              <option value="groq">Groq</option>
              <option value="openrouter">OpenRouter</option>
              <option value="ollama">Ollama (Local)</option>
              <option value="custom">Custom OpenAI-Compatible</option>
            </select>
          </div>

          <div className="form-field">
            <label>Model Name</label>
            <input
              className="hud-input"
              value={form.llm_model}
              onChange={(e) => setForm({ ...form, llm_model: e.target.value })}
              placeholder="e.g. gpt-4o-mini, gemini-2.5-flash, llama3.2"
            />
          </div>

          <div className="form-field">
            <label>Custom Base URL (Optional)</label>
            <input
              className="hud-input"
              value={form.llm_base_url}
              onChange={(e) => setForm({ ...form, llm_base_url: e.target.value })}
              placeholder="Leave blank for provider default"
            />
          </div>

          <div className="form-field">
            <label>Temperature ({form.llm_temperature})</label>
            <input
              type="range"
              min="0"
              max="1.5"
              step="0.1"
              value={form.llm_temperature}
              onChange={(e) => setForm({ ...form, llm_temperature: e.target.value })}
              style={{ width: '100%' }}
            />
          </div>

          <div className="form-field">
            <label>Wake Phrase</label>
            <input
              className="hud-input"
              value={form.saty_wake_word}
              onChange={(e) => setForm({ ...form, saty_wake_word: e.target.value })}
            />
          </div>

          <div className="form-field">
            <label>Edge TTS Voice</label>
            <select
              className="hud-select"
              value={form.tts_voice}
              onChange={(e) => setForm({ ...form, tts_voice: e.target.value })}
            >
              {(voices || []).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field">
            <label>Default Weather City</label>
            <input
              className="hud-input"
              value={form.weather_city}
              onChange={(e) => setForm({ ...form, weather_city: e.target.value })}
            />
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 16 }}>
            <button type="button" className="hud-btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="hud-btn primary">
              <Save size={14} /> Apply Settings
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
