import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Cpu, Monitor, OctagonAlert, RotateCcw, Settings, ShieldCheck } from 'lucide-react';
import AiCore from './components/AiCore.jsx';
import ChatPanel from './components/ChatPanel.jsx';
import ConfirmationModal from './components/ConfirmationModal.jsx';
import LeftSidebar from './components/LeftSidebar.jsx';
import PCControlDashboard from './components/PCControlDashboard.jsx';
import SettingsModal from './components/SettingsModal.jsx';
import SystemTelemetry from './components/SystemTelemetry.jsx';
import { WavMicRecorder, listBrowserMicrophones } from './utils/audioRecorder.js';

const WAKE_REGEX = /\b(hey\s+saty|hey\s+sati|hey\s+satya|ok\s+saty|okay\s+saty|saty)\b/i;

export default function App() {
  const [assistantState, setAssistantState] = useState('offline'); // idle | listening | processing | speaking | error | offline
  const [emergencyStopped, setEmergencyStopped] = useState(false);
  const [telemetry, setTelemetry] = useState(null);
  const [volume, setVolume] = useState({ volume: 50, muted: false });
  const [webcam, setWebcam] = useState({ enabled: false });

  const [conversations, setConversations] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [streamingText, setStreamingText] = useState('');

  const [memories, setMemories] = useState([]);
  const [reminders, setReminders] = useState([]);
  const [pendingConfirmation, setPendingConfirmation] = useState(null);

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [activeView, setActiveView] = useState('assistant'); // assistant | pc
  const [settings, setSettings] = useState(null);
  const [voices, setVoices] = useState([]);

  const [continuousListening, setContinuousListening] = useState(false);
  const [pushToTalkActive, setPushToTalkActive] = useState(false);
  const [voiceOutputEnabled, setVoiceOutputEnabled] = useState(true);
  const [audioLevel, setAudioLevel] = useState(0);
  const [micStatus, setMicStatus] = useState('standby'); // standby | listening | processing | error
  const [micError, setMicError] = useState('');
  const [recognizedCommand, setRecognizedCommand] = useState('');
  const [microphones, setMicrophones] = useState([]);
  const [selectedMicId, setSelectedMicId] = useState('');

  const wsRef = useRef(null);
  const audioRef = useRef(null);
  const recognitionRef = useRef(null);
  const wavRecorderRef = useRef(null);
  const continuousRef = useRef(false);
  const pttRef = useRef(false);
  const voiceOutRef = useRef(true);
  const activeConvRef = useRef(null);
  const streamBufferRef = useRef('');
  const lastVoiceSentRef = useRef({ text: '', ts: 0 });

  useEffect(() => {
    continuousRef.current = continuousListening;
  }, [continuousListening]);

  useEffect(() => {
    pttRef.current = pushToTalkActive;
  }, [pushToTalkActive]);

  useEffect(() => {
    voiceOutRef.current = voiceOutputEnabled;
  }, [voiceOutputEnabled]);

  useEffect(() => {
    activeConvRef.current = activeConvId;
  }, [activeConvId]);

  const loadSidebarData = useCallback(async () => {
    try {
      const [cRes, mRes, rRes, sRes, vRes, hRes] = await Promise.all([
        fetch('/api/conversations'),
        fetch('/api/memories'),
        fetch('/api/integrations/reminders?include_completed=true'),
        fetch('/api/settings'),
        fetch('/api/voice/voices'),
        fetch('/api/health'),
      ]);
      if (cRes.ok) setConversations((await cRes.json()).conversations || []);
      if (mRes.ok) setMemories((await mRes.json()).memories || []);
      if (rRes.ok) setReminders((await rRes.json()).reminders || []);
      if (sRes.ok) setSettings(await sRes.json());
      if (vRes.ok) setVoices((await vRes.json()).voices || []);
      if (hRes.ok) {
        const h = await hRes.json();
        setEmergencyStopped(Boolean(h.emergency_stopped));
        setWebcam(h.webcam || { enabled: false });
      }
      const mics = await listBrowserMicrophones();
      if (mics.length > 0) setMicrophones(mics);
    } catch {
      // Backend offline handled by WS status
    }
  }, []);

  const stopSpeaking = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.src = '';
      audioRef.current = null;
    }
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'interrupt' }));
    }
    setAudioLevel(0);
    setAssistantState((prev) => (prev === 'speaking' || prev === 'processing' ? (continuousRef.current ? 'listening' : 'idle') : prev));
  }, []);

  const speakWithBrowserFallback = useCallback((fallbackText) => {
    if ('speechSynthesis' in window && fallbackText) {
      setAssistantState('speaking');
      const utter = new SpeechSynthesisUtterance(fallbackText);
      utter.lang = 'en-GB';
      utter.rate = 1.02;
      utter.onend = () => {
        setAudioLevel(0);
        setAssistantState(continuousRef.current ? 'listening' : 'idle');
      };
      utter.onerror = () => {
        setAudioLevel(0);
        setAssistantState(continuousRef.current ? 'listening' : 'idle');
      };
      setAudioLevel(0.45);
      window.speechSynthesis.speak(utter);
    } else {
      setAssistantState(continuousRef.current ? 'listening' : 'idle');
    }
  }, []);

  const playAssistantAudio = useCallback(
    (audioPayload, fallbackText) => {
      if (!voiceOutRef.current) {
        setAssistantState(continuousRef.current ? 'listening' : 'idle');
        return;
      }

      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.src = '';
        audioRef.current = null;
      }
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }

      if (audioPayload?.ok && audioPayload.audio_base64) {
        setAssistantState('speaking');
        const audio = new Audio(`data:${audioPayload.mime_type || 'audio/mpeg'};base64,${audioPayload.audio_base64}`);
        audioRef.current = audio;

        const lvlTimer = setInterval(() => {
          setAudioLevel(0.32 + Math.random() * 0.45);
        }, 90);

        const cleanup = () => {
          clearInterval(lvlTimer);
          setAudioLevel(0);
          if (audioRef.current === audio) audioRef.current = null;
        };

        audio.onended = () => {
          cleanup();
          setAssistantState(continuousRef.current ? 'listening' : 'idle');
        };
        audio.onerror = () => {
          cleanup();
          speakWithBrowserFallback(fallbackText);
        };
        audio.play().catch(() => {
          cleanup();
          speakWithBrowserFallback(fallbackText);
        });
        return;
      }

      speakWithBrowserFallback(fallbackText);
    },
    [speakWithBrowserFallback]
  );

  // Connect WebSocket
  useEffect(() => {
    let ws;
    let reconnectTimer;
    let unmounted = false;

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/ws`;
      ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        loadSidebarData();
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'connected') {
            setEmergencyStopped(Boolean(msg.emergency_stopped));
            setAssistantState(msg.emergency_stopped ? 'error' : 'idle');
            if (msg.telemetry) setTelemetry(msg.telemetry);
            if (msg.volume) setVolume(msg.volume);
          } else if (msg.type === 'telemetry') {
            if (msg.telemetry) setTelemetry(msg.telemetry);
            if (msg.volume) setVolume(msg.volume);
            if (msg.webcam) setWebcam(msg.webcam);
          } else if (msg.type === 'state') {
            setAssistantState(msg.state || 'idle');
          } else if (msg.type === 'token') {
            streamBufferRef.current += msg.token;
            setStreamingText(streamBufferRef.current);
          } else if (msg.type === 'response') {
            streamBufferRef.current = '';
            setStreamingText('');
            if (msg.conversation_id) setActiveConvId(msg.conversation_id);
            setMessages((prev) => [
              ...prev,
              { id: `asst-${Date.now()}`, role: 'assistant', content: msg.reply },
            ]);
            if (msg.pending_confirmations?.length > 0) {
              setPendingConfirmation(msg.pending_confirmations[0]);
            }
            if (msg.action_result?.type === 'confirmation_required' && msg.action_result?.data?.confirmation) {
              setPendingConfirmation(msg.action_result.data.confirmation);
            }
            loadSidebarData();
            playAssistantAudio(msg.audio, msg.reply);
          } else if (msg.type === 'emergency_stop') {
            stopSpeaking();
            setEmergencyStopped(true);
            setAssistantState('error');
            setWebcam({ enabled: false });
          } else if (msg.type === 'error') {
            streamBufferRef.current = '';
            setStreamingText('');
            setAssistantState('error');
            setMessages((prev) => [
              ...prev,
              { id: `err-${Date.now()}`, role: 'assistant', content: msg.message || 'An error occurred.' },
            ]);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        if (!unmounted) {
          setAssistantState('offline');
          reconnectTimer = setTimeout(connect, 2500);
        }
      };
    };

    connect();
    return () => {
      unmounted = true;
      clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [loadSidebarData, playAssistantAudio, stopSpeaking]);

  const sendMessage = useCallback(
    async (text, opts = {}) => {
      const trimmed = (text || '').trim();
      if (!trimmed) return;
      const isVoice = Boolean(opts.isVoice);

      // Client-side duplicate voice command guard (2.5s cooldown)
      if (isVoice) {
        const now = Date.now();
        const norm = trimmed.toLowerCase().replace(/[^\w\s]/g, '').trim();
        if (lastVoiceSentRef.current.text === norm && now - lastVoiceSentRef.current.ts < 2500) {
          return;
        }
        lastVoiceSentRef.current = { text: norm, ts: now };
        setRecognizedCommand(trimmed);
      }

      stopSpeaking();
      setMessages((prev) => [...prev, { id: `user-${Date.now()}`, role: 'user', content: trimmed }]);
      streamBufferRef.current = '';
      setStreamingText('');
      setAssistantState('processing');

      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: 'chat',
            message: trimmed,
            conversation_id: activeConvRef.current,
            speak: voiceOutRef.current,
            is_voice: isVoice,
          })
        );
        return;
      }

      // REST fallback
      try {
        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message: trimmed,
            conversation_id: activeConvRef.current,
            speak: voiceOutRef.current,
            is_voice: isVoice,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Chat failed');
        if (data.duplicate_ignored) {
          setAssistantState(continuousRef.current ? 'listening' : 'idle');
          return;
        }
        setActiveConvId(data.conversation_id);
        setMessages((prev) => [...prev, { id: `asst-${Date.now()}`, role: 'assistant', content: data.reply }]);
        playAssistantAudio(data.audio, data.reply);
        loadSidebarData();
      } catch (err) {
        setAssistantState('error');
        setMessages((prev) => [...prev, { id: `err-${Date.now()}`, role: 'assistant', content: err.message }]);
      }
    },
    [loadSidebarData, playAssistantAudio, stopSpeaking]
  );

  // Dual-engine voice recognition: Web Speech API + WAV /api/voice/stt fallback with real AudioContext meter
  const startSpeechRecognition = useCallback(
    async (mode) => {
      setMicError('');
      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

      // Refresh mic permission + device list cleanly on first voice trigger
      if (navigator.mediaDevices?.getUserMedia) {
        try {
          const probeStream = await navigator.mediaDevices.getUserMedia({
            audio: selectedMicId ? { deviceId: { exact: selectedMicId } } : true,
          });
          probeStream.getTracks().forEach((t) => t.stop());
          const mics = await listBrowserMicrophones();
          if (mics.length > 0) setMicrophones(mics);
        } catch (permErr) {
          setMicStatus('error');
          setMicError(`Microphone access failed: ${permErr.message}. Check Windows & browser microphone permissions.`);
          setContinuousListening(false);
          continuousRef.current = false;
          setPushToTalkActive(false);
          pttRef.current = false;
          return;
        }
      }

      if (!SpeechRec || mode === 'ptt_wav') {
        if (mode === 'continuous') {
          setMicStatus('error');
          setMicError('Continuous wake-word listening requires Chrome or Edge Web Speech API. Use Hold PTT for WAV recording.');
          setContinuousListening(false);
          continuousRef.current = false;
          return;
        }
        // Start WAV Push-to-Talk recording via AudioContext
        try {
          const rec = new WavMicRecorder();
          wavRecorderRef.current = rec;
          await rec.start(selectedMicId, (lvl) => setAudioLevel(lvl));
          setMicStatus('listening');
          setAssistantState('listening');
        } catch (err) {
          setMicStatus('error');
          setMicError(err.message);
          setPushToTalkActive(false);
        }
        return;
      }

      try {
        recognitionRef.current?.stop();
      } catch {}

      const rec = new SpeechRec();
      rec.lang = 'en-US';
      rec.interimResults = false;
      rec.continuous = mode === 'continuous';
      recognitionRef.current = rec;

      let fatalError = false;

      rec.onstart = () => {
        setMicStatus('listening');
        setAssistantState('listening');
        setAudioLevel(0.35);
      };

      rec.onresult = (event) => {
        const result = event.results[event.results.length - 1];
        if (!result || !result.isFinal) return;
        const transcript = result[0]?.transcript?.trim();
        if (!transcript) return;

        setRecognizedCommand(transcript);
        if (mode === 'ptt') {
          sendMessage(transcript, { isVoice: true });
        } else if (WAKE_REGEX.test(transcript)) {
          sendMessage(transcript, { isVoice: true });
        }
      };

      rec.onerror = (evt) => {
        const code = evt?.error || 'unknown';
        setAudioLevel(0);
        if (code === 'no-speech') return;
        if (code === 'not-allowed' || code === 'service-not-allowed' || code === 'audio-capture') {
          fatalError = true;
          setMicStatus('error');
          setMicError(`Microphone blocked or unavailable (${code}).`);
          setContinuousListening(false);
          continuousRef.current = false;
          setPushToTalkActive(false);
        } else if (code === 'network') {
          fatalError = true;
          setMicStatus('error');
          setMicError('Browser Speech API network error. Switching PTT to local WAV recording fallback.');
          setContinuousListening(false);
          continuousRef.current = false;
        }
      };

      rec.onend = () => {
        setAudioLevel(0);
        if (mode === 'continuous' && continuousRef.current && !fatalError) {
          setTimeout(() => {
            if (continuousRef.current) {
              try {
                rec.start();
              } catch {}
            }
          }, 350);
        } else {
          if (!fatalError) setMicStatus('standby');
          if (mode === 'ptt') setPushToTalkActive(false);
          setAssistantState((prev) => (prev === 'listening' ? 'idle' : prev));
        }
      };

      try {
        rec.start();
      } catch (err) {
        setMicStatus('error');
        setMicError(`Failed to start speech recognition: ${err.message}`);
      }
    },
    [selectedMicId, sendMessage]
  );

  const toggleContinuousListening = () => {
    if (continuousListening) {
      setContinuousListening(false);
      continuousRef.current = false;
      try {
        recognitionRef.current?.stop();
      } catch {}
      setMicStatus('standby');
      setAssistantState('idle');
    } else {
      setContinuousListening(true);
      continuousRef.current = true;
      startSpeechRecognition('continuous');
    }
  };

  const handlePushToTalkStart = () => {
    if (pushToTalkActive) return;
    setPushToTalkActive(true);
    pttRef.current = true;
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    startSpeechRecognition(SpeechRec && !micError.includes('network') ? 'ptt' : 'ptt_wav');
  };

  const handlePushToTalkEnd = async () => {
    if (!pttRef.current) return;
    setPushToTalkActive(false);
    pttRef.current = false;
    setAudioLevel(0);

    if (wavRecorderRef.current) {
      setMicStatus('processing');
      setAssistantState('processing');
      const wavBlob = await wavRecorderRef.current.stop();
      wavRecorderRef.current = null;
      if (wavBlob) {
        try {
          const fd = new FormData();
          fd.append('file', wavBlob, 'ptt.wav');
          const res = await fetch('/api/voice/stt', { method: 'POST', body: fd });
          const data = await res.json();
          if (data.ok && data.text) {
            setMicStatus('standby');
            sendMessage(data.text, { isVoice: true });
          } else {
            setMicStatus('error');
            setMicError(data.error || 'Could not transcribe audio.');
            setAssistantState('idle');
          }
        } catch (err) {
          setMicStatus('error');
          setMicError(err.message);
          setAssistantState('idle');
        }
      } else {
        setMicStatus('standby');
        setAssistantState('idle');
      }
      return;
    }

    try {
      recognitionRef.current?.stop();
    } catch {}
  };

  const handleSelectConversation = async (convId) => {
    const res = await fetch(`/api/conversations/${convId}`);
    if (res.ok) {
      const data = await res.json();
      setActiveConvId(convId);
      setMessages(data.messages || []);
    }
  };

  const handleNewConversation = () => {
    setActiveConvId(null);
    setMessages([]);
    setStreamingText('');
  };

  const handleDeleteConversation = async (convId) => {
    await fetch(`/api/conversations/${convId}`, { method: 'DELETE' });
    if (convId === activeConvId) handleNewConversation();
    loadSidebarData();
  };

  const handleAddMemory = async (mem) => {
    await fetch('/api/memories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(mem),
    });
    loadSidebarData();
  };

  const handleDeleteMemory = async (id) => {
    await fetch(`/api/memories/${id}`, { method: 'DELETE' });
    loadSidebarData();
  };

  const handleAddReminder = async (rem) => {
    await fetch('/api/integrations/reminders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(rem),
    });
    loadSidebarData();
  };

  const handleToggleReminder = async (id, completed) => {
    await fetch(`/api/integrations/reminders/${id}?completed=${completed}`, { method: 'PATCH' });
    loadSidebarData();
  };

  const handleDeleteReminder = async (id) => {
    await fetch(`/api/integrations/reminders/${id}`, { method: 'DELETE' });
    loadSidebarData();
  };

  const handleVolumeChange = async (level) => {
    setVolume((v) => ({ ...v, volume: level, muted: false }));
    await fetch('/api/automation/volume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ level }),
    });
  };

  const handleMuteToggle = async (muted) => {
    setVolume((v) => ({ ...v, muted }));
    await fetch('/api/automation/volume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ muted }),
    });
  };

  const handleToggleWebcam = async () => {
    if (webcam?.enabled) {
      const res = await fetch('/api/vision/webcam/deactivate', { method: 'POST' });
      const data = await res.json();
      setWebcam({ enabled: Boolean(data.enabled) });
      setMessages((prev) => [...prev, { id: `cam-${Date.now()}`, role: 'assistant', content: data.message }]);
    } else {
      setPendingConfirmation({
        confirmation_id: '__webcam_direct__',
        action_type: 'activate_webcam',
        description: 'Grant SATY explicit permission to activate your laptop webcam via OpenCV?',
        risk_level: 'medium',
      });
    }
  };

  const handleCaptureWebcam = async () => {
    setAssistantState('processing');
    const res = await fetch('/api/vision/webcam/capture', { method: 'POST' });
    const data = await res.json();
    setAssistantState('idle');
    const reply = data.analysis?.analysis || data.message || 'Webcam capture completed.';
    setMessages((prev) => [...prev, { id: `vis-${Date.now()}`, role: 'assistant', content: reply }]);
  };

  const handleUploadImage = async (file, prompt) => {
    setAssistantState('processing');
    setMessages((prev) => [...prev, { id: `uimg-${Date.now()}`, role: 'user', content: `[Image: ${file.name}] ${prompt}` }]);
    const fd = new FormData();
    fd.append('file', file);
    fd.append('prompt', prompt);
    if (activeConvRef.current) fd.append('conversation_id', activeConvRef.current);

    try {
      const res = await fetch('/api/vision/analyze', { method: 'POST', body: fd });
      const data = await res.json();
      setActiveConvId(data.conversation_id);
      setMessages((prev) => [...prev, { id: `aimg-${Date.now()}`, role: 'assistant', content: data.reply }]);
      setAssistantState('idle');
      loadSidebarData();
    } catch (err) {
      setAssistantState('error');
      setMessages((prev) => [...prev, { id: `eimg-${Date.now()}`, role: 'assistant', content: err.message }]);
    }
  };

  const handleRequestScreenshot = async () => {
    const res = await fetch('/api/automation/execute', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'screenshot', target: '' }),
    });
    const data = await res.json();
    if (data.requires_confirmation && data.confirmation) {
      setPendingConfirmation(data.confirmation);
    }
  };

  const handleResolveConfirmation = async (confirmationId, approved) => {
    setPendingConfirmation(null);
    if (confirmationId === '__webcam_direct__') {
      if (!approved) return;
      const res = await fetch('/api/vision/webcam/activate?explicit_permission=true', { method: 'POST' });
      const data = await res.json();
      setWebcam({ enabled: Boolean(data.enabled) });
      setMessages((prev) => [...prev, { id: `cam-${Date.now()}`, role: 'assistant', content: data.message }]);
      return;
    }

    const res = await fetch(`/api/confirmations/${confirmationId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved }),
    });
    const data = await res.json();
    const summary = data.result?.message || data.message || (approved ? 'Action executed.' : 'Action denied.');
    setMessages((prev) => [...prev, { id: `conf-${Date.now()}`, role: 'assistant', content: summary }]);
    loadSidebarData();
  };

  const handleEmergencyStop = async () => {
    stopSpeaking();
    setContinuousListening(false);
    try {
      recognitionRef.current?.stop();
    } catch {}
    await fetch('/api/emergency-stop', { method: 'POST' });
    setEmergencyStopped(true);
    setAssistantState('error');
    setWebcam({ enabled: false });
  };

  const handleResetEmergencyStop = async () => {
    await fetch('/api/emergency-stop/reset', { method: 'POST' });
    setEmergencyStopped(false);
    setAssistantState('idle');
  };

  const handleSaveSettings = async (patch) => {
    const res = await fetch('/api/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
    if (res.ok) {
      const data = await res.json();
      setSettings(data.settings);
      setSettingsOpen(false);
    }
  };

  return (
    <div className="saty-shell">
      <header className="hud-header">
        <div className="brand-group">
          <div className="brand-mark">S</div>
          <div>
            <div className="brand-title">SATY</div>
            <div className="brand-sub">Personal AI Desktop Interface • Built for Satyansh</div>
          </div>
        </div>

        <div className="header-controls">
          <div style={{ display: 'flex', gap: 6, marginRight: 6 }}>
            <button
              className={`hud-btn ${activeView === 'assistant' ? 'primary' : ''}`}
              onClick={() => setActiveView('assistant')}
            >
              <Cpu size={14} /> Assistant Core
            </button>
            <button
              className={`hud-btn ${activeView === 'pc' ? 'primary' : ''}`}
              onClick={() => setActiveView('pc')}
            >
              <Monitor size={14} /> PC Control
            </button>
          </div>

          <div className={`status-pill ${assistantState}`}>
            <span className="status-dot" />
            <span>{assistantState}</span>
          </div>

          {emergencyStopped ? (
            <button className="hud-btn primary" onClick={handleResetEmergencyStop}>
              <RotateCcw size={14} /> Resume Core
            </button>
          ) : (
            <button className="hud-btn danger" onClick={handleEmergencyStop}>
              <OctagonAlert size={14} /> Emergency Stop
            </button>
          )}

          <button className="hud-btn" onClick={() => setSettingsOpen(true)}>
            <Settings size={14} /> Settings
          </button>
        </div>
      </header>

      {activeView === 'pc' ? (
        <PCControlDashboard
          telemetry={telemetry}
          onTriggerConfirmation={setPendingConfirmation}
          onResolveConfirmation={handleResolveConfirmation}
          onRequestScreenshot={handleRequestScreenshot}
        />
      ) : (
        <main className="hud-grid">
          <LeftSidebar
            conversations={conversations}
            activeConvId={activeConvId}
            memories={memories}
            reminders={reminders}
            onSelectConversation={handleSelectConversation}
            onNewConversation={handleNewConversation}
            onDeleteConversation={handleDeleteConversation}
            onAddMemory={handleAddMemory}
            onDeleteMemory={handleDeleteMemory}
            onAddReminder={handleAddReminder}
            onToggleReminder={handleToggleReminder}
            onDeleteReminder={handleDeleteReminder}
          />

          <div className="center-column">
            <AiCore
              state={assistantState}
              audioLevel={audioLevel}
              wakeWord={settings?.saty_wake_word || 'Hey SATY'}
            />
            <ChatPanel
              messages={messages}
              streamingText={streamingText}
              assistantState={assistantState}
              continuousListening={continuousListening}
              pushToTalkActive={pushToTalkActive}
              voiceOutputEnabled={voiceOutputEnabled}
              micStatus={micStatus}
              micError={micError}
              recognizedCommand={recognizedCommand}
              microphones={microphones}
              selectedMicId={selectedMicId}
              onSelectMic={setSelectedMicId}
              onSendMessage={sendMessage}
              onUploadImage={handleUploadImage}
              onToggleContinuousListening={toggleContinuousListening}
              onPushToTalkStart={handlePushToTalkStart}
              onPushToTalkEnd={handlePushToTalkEnd}
              onStopSpeaking={stopSpeaking}
              onToggleVoiceOutput={() => setVoiceOutputEnabled((v) => !v)}
            />
          </div>

          <SystemTelemetry
            telemetry={telemetry}
            volume={volume}
            webcam={webcam}
            onVolumeChange={handleVolumeChange}
            onMuteToggle={handleMuteToggle}
            onToggleWebcam={handleToggleWebcam}
            onCaptureWebcam={handleCaptureWebcam}
            onQuickPrompt={sendMessage}
            onRequestScreenshot={handleRequestScreenshot}
          />
        </main>
      )}

      <SettingsModal
        open={settingsOpen}
        settings={settings}
        voices={voices}
        onClose={() => setSettingsOpen(false)}
        onSave={handleSaveSettings}
      />

      <ConfirmationModal
        confirmation={pendingConfirmation}
        onResolve={handleResolveConfirmation}
      />
    </div>
  );
}
