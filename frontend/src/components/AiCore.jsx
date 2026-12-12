import React, { useEffect, useRef } from 'react';

const STATE_LABELS = {
  idle: 'CORE STANDBY — SAY "HEY SATY"',
  listening: 'LISTENING FOR VOICE COMMAND...',
  processing: 'NEURAL ROUTING & REASONING...',
  speaking: 'VOCAL SYNTHESIS ACTIVE',
  error: 'ALERT / SAFETY INTERLOCK ACTIVE',
  offline: 'BACKEND LINK OFFLINE',
};

export default function AiCore({ state, audioLevel = 0, wakeWord = 'Hey SATY' }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let rafId;
    let phase = 0;

    const draw = () => {
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);

      const mid = h / 2;
      const isActive = state === 'listening' || state === 'speaking' || state === 'processing';
      const baseAmp =
        state === 'speaking'
          ? 14 + audioLevel * 18
          : state === 'listening'
            ? 10 + audioLevel * 20
            : state === 'processing'
              ? 9
              : 2.5;

      const strokeColor =
        state === 'listening'
          ? '#00f5a0'
          : state === 'processing'
            ? '#ffb020'
            : state === 'error' || state === 'offline'
              ? '#ff3b5c'
              : '#00e5ff';

      // Primary harmonic waveform
      ctx.beginPath();
      ctx.lineWidth = 2;
      ctx.strokeStyle = strokeColor;
      for (let x = 0; x < w; x += 2) {
        const norm = x / w;
        const envelope = Math.sin(norm * Math.PI);
        const y =
          mid +
          Math.sin(x * 0.045 + phase) * baseAmp * envelope +
          Math.sin(x * 0.11 - phase * 1.6) * (baseAmp * 0.35) * envelope;
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();

      // Secondary subtle echo wave
      ctx.beginPath();
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(30, 144, 255, 0.45)';
      for (let x = 0; x < w; x += 3) {
        const norm = x / w;
        const envelope = Math.sin(norm * Math.PI);
        const y = mid + Math.cos(x * 0.035 - phase * 0.8) * (baseAmp * 0.65) * envelope;
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();

      phase += isActive ? 0.16 : 0.045;
      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafId);
  }, [state, audioLevel]);

  const caption =
    state === 'idle'
      ? `CORE STANDBY — SAY "${wakeWord.toUpperCase()}"`
      : STATE_LABELS[state] || 'STANDBY';

  return (
    <div className={`core-stage state-${state}`}>
      <div className="core-rings" aria-label={`SATY state: ${state}`}>
        <div className="ring ring-outer" />
        <div className="ring ring-mid" />
        <div className="ring ring-inner" />
        <div className="core-orb">SATY</div>
      </div>
      <canvas ref={canvasRef} className="waveform-canvas" width={520} height={46} />
      <div className="core-caption">{caption}</div>
    </div>
  );
}
