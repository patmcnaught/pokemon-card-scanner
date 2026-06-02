/**
 * Settings View
 *
 * Configuration and settings for the app, including eBay integration.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { checkEbayHealth, type EbayHealthCheck } from "../api";

export function SettingsView() {
  const [activeTab, setActiveTab] = useState<"ebay" | "general">("ebay");

  return (
    <div className="settings-view">
      <div className="settings-header">
        <h1>Settings</h1>
      </div>

      <div className="settings-tabs">
        <button
          className={activeTab === "ebay" ? "active" : ""}
          onClick={() => setActiveTab("ebay")}
        >
          eBay Integration
        </button>
        <button
          className={activeTab === "general" ? "active" : ""}
          onClick={() => setActiveTab("general")}
        >
          General
        </button>
      </div>

      <div className="settings-content">
        {activeTab === "ebay" && <EbaySettings />}
        {activeTab === "general" && <GeneralSettings />}
      </div>
    </div>
  );
}

function EbaySettings() {
  const { data: healthCheck, isLoading, refetch } = useQuery<EbayHealthCheck>({
    queryKey: ["ebay-health"],
    queryFn: checkEbayHealth,
    retry: false,
  });

  const handleStartOAuth = async () => {
    // Get current domain/origin
    const redirectUri = `${window.location.origin}/api/ebay/auth/callback`;

    try {
      const response = await fetch(`/api/ebay/auth/start?redirect_uri=${encodeURIComponent(redirectUri)}`);
      const data = await response.json();

      if (data.authorization_url) {
        // Redirect to eBay authorization page
        window.location.href = data.authorization_url;
      }
    } catch (error) {
      alert(`Failed to start OAuth: ${error}`);
    }
  };

  return (
    <div className="ebay-settings">
      <h2>eBay Listing Configuration</h2>

      <div className="settings-section">
        <h3>Connection Status</h3>
        <div className="button-group">
          <button
            onClick={() => refetch()}
            disabled={isLoading}
            className="btn-secondary"
          >
            {isLoading ? "Checking..." : "Check Configuration"}
          </button>
          <button
            onClick={handleStartOAuth}
            className="btn-primary"
          >
            Connect to eBay
          </button>
        </div>

        {healthCheck && !healthCheck.configured && (
          <div className="alert alert-error">
            <h4>eBay Not Configured</h4>
            <p>The following environment variables are missing or invalid:</p>
            <ul>
              {healthCheck.errors.map((error, idx) => (
                <li key={idx}>{error}</li>
              ))}
            </ul>
            <div className="config-help">
              <h5>Setup Instructions:</h5>
              <ol>
                <li>Create a developer account at <a href="https://developer.ebay.com" target="_blank" rel="noopener noreferrer">developer.ebay.com</a></li>
                <li>Create an application and get your Client ID and Client Secret</li>
                <li>Generate a User Token (OAuth refresh token)</li>
                <li>Create business policies in My eBay (Payment, Return, Fulfillment)</li>
                <li>Set up a merchant location in My eBay</li>
                <li>Add all credentials to your <code>.env</code> file:
                  <pre>{`EBAY_ENV=sandbox
EBAY_CLIENT_ID=your_client_id
EBAY_CLIENT_SECRET=your_client_secret
EBAY_REFRESH_TOKEN=your_refresh_token
EBAY_PAYMENT_POLICY_ID=your_policy_id
EBAY_RETURN_POLICY_ID=your_policy_id
EBAY_FULFILLMENT_POLICY_ID=your_policy_id
EBAY_MERCHANT_LOCATION_KEY=your_location_key`}</pre>
                </li>
                <li>Restart the server</li>
              </ol>
            </div>
          </div>
        )}

        {healthCheck && healthCheck.configured && (
          <div className="alert alert-success">
            <h4>✓ eBay Ready</h4>
            <p>eBay integration is properly configured and ready to use.</p>
            {healthCheck.warnings.length > 0 && (
              <>
                <h5>Warnings:</h5>
                <ul>
                  {healthCheck.warnings.map((warning, idx) => (
                    <li key={idx}>{warning}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </div>

      <div className="settings-section">
        <h3>About eBay Integration</h3>
        <p>
          The eBay integration allows you to publish matched Pokemon cards directly to eBay
          without exporting to CSV. Features include:
        </p>
        <ul>
          <li>Automatic image upload to eBay Picture Services</li>
          <li>Bulk publishing with progress tracking</li>
          <li>Per-card error reporting</li>
          <li>Automatic title and description generation</li>
          <li>Integration with your eBay business policies</li>
        </ul>
      </div>

      <style>{`
        .settings-view {
          padding: 2rem;
          max-width: 1200px;
          margin: 0 auto;
        }

        .settings-header h1 {
          color: var(--gold);
          margin-bottom: 2rem;
        }

        .settings-tabs {
          display: flex;
          gap: 1rem;
          margin-bottom: 2rem;
          border-bottom: 2px solid var(--border);
        }

        .settings-tabs button {
          padding: 0.75rem 1.5rem;
          background: transparent;
          border: none;
          color: var(--text-muted);
          font-family: 'Space Grotesk', monospace;
          font-size: 1rem;
          font-weight: 500;
          cursor: pointer;
          border-bottom: 3px solid transparent;
          transition: all 0.2s;
        }

        .settings-tabs button:hover {
          color: var(--text);
        }

        .settings-tabs button.active {
          color: var(--gold);
          border-bottom-color: var(--gold);
        }

        .settings-content {
          background: var(--bg-secondary);
          border: 1px solid var(--border);
          border-radius: 12px;
          padding: 2rem;
        }

        .ebay-settings h2 {
          color: var(--gold);
          margin-top: 0;
        }

        .settings-section {
          margin-bottom: 2rem;
          padding-bottom: 2rem;
          border-bottom: 1px solid var(--border);
        }

        .settings-section:last-child {
          border-bottom: none;
          margin-bottom: 0;
          padding-bottom: 0;
        }

        .settings-section h3 {
          color: var(--text);
          margin-bottom: 1rem;
        }

        .settings-section h4 {
          margin: 0 0 0.5rem 0;
        }

        .settings-section h5 {
          margin: 1rem 0 0.5rem 0;
          color: var(--text);
        }

        .button-group {
          display: flex;
          gap: 1rem;
          margin-bottom: 1rem;
        }

        .btn-secondary, .btn-primary {
          padding: 0.5rem 1rem;
          border-radius: 6px;
          font-family: 'Space Grotesk', monospace;
          font-weight: 500;
          cursor: pointer;
          transition: all 0.2s;
          border: none;
        }

        .btn-secondary {
          background: var(--border);
          color: #fff;
        }

        .btn-secondary:hover:not(:disabled) {
          background: #3a5f8f;
        }

        .btn-secondary:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .btn-primary {
          background: linear-gradient(135deg, #ffd700 0%, #ffed4e 100%);
          color: #000;
          font-weight: 600;
        }

        .btn-primary:hover:not(:disabled) {
          transform: translateY(-2px);
          box-shadow: 0 4px 12px rgba(255, 215, 0, 0.3);
        }

        .btn-primary:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .alert {
          padding: 1rem;
          border-radius: 8px;
          margin-top: 1rem;
        }

        .alert-error {
          background: rgba(220, 53, 69, 0.1);
          border: 1px solid #dc3545;
          color: #ff6b6b;
        }

        .alert-success {
          background: rgba(40, 167, 69, 0.1);
          border: 1px solid #28a745;
          color: #51cf66;
        }

        .alert ul {
          margin: 0.5rem 0 0 1.5rem;
          padding: 0;
        }

        .alert a {
          color: #51cf66;
          text-decoration: underline;
        }

        .config-help {
          margin-top: 1.5rem;
          padding-top: 1rem;
          border-top: 1px solid rgba(220, 53, 69, 0.3);
        }

        .config-help ol {
          margin: 0.5rem 0 0 1.5rem;
          padding: 0;
        }

        .config-help li {
          margin-bottom: 0.5rem;
        }

        .config-help code {
          background: rgba(0, 0, 0, 0.3);
          padding: 0.2rem 0.4rem;
          border-radius: 3px;
          font-family: monospace;
        }

        .config-help pre {
          background: rgba(0, 0, 0, 0.3);
          padding: 1rem;
          border-radius: 6px;
          overflow-x: auto;
          margin: 0.5rem 0;
          font-family: monospace;
          font-size: 0.875rem;
        }
      `}</style>
    </div>
  );
}

function GeneralSettings() {
  return (
    <div className="general-settings">
      <h2>General Settings</h2>
      <p>General app settings coming soon...</p>
    </div>
  );
}
