import React from 'react';
import { ShieldAlert, Check, X } from 'lucide-react';

export default function ConfirmationModal({ confirmation, onResolve }) {
  if (!confirmation) return null;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-card">
        <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <ShieldAlert size={18} color="#ffb020" />
          Explicit Permission Required
        </h3>
        <p style={{ fontSize: 13.5, lineHeight: 1.5, color: '#e6f4ff', marginBottom: 12 }}>
          {confirmation.description}
        </p>
        <div className="hud-card" style={{ fontSize: 12, fontFamily: 'var(--font-mono)' }}>
          <div>Action: {confirmation.action_type}</div>
          <div>Risk Level: {String(confirmation.risk_level || 'medium').toUpperCase()}</div>
          <div>Request ID: {confirmation.confirmation_id}</div>
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 14 }}>
          <button
            className="hud-btn danger"
            onClick={() => onResolve(confirmation.confirmation_id, false)}
          >
            <X size={14} /> Deny
          </button>
          <button
            className="hud-btn primary"
            onClick={() => onResolve(confirmation.confirmation_id, true)}
          >
            <Check size={14} /> Approve Action
          </button>
        </div>
      </div>
    </div>
  );
}
