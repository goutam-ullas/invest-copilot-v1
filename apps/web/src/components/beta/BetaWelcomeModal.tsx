"use client";

import { useState, useEffect } from "react";
import { supabase } from "@/lib/supabase";

export function BetaWelcomeModal() {
  const [show, setShow] = useState(false);

  useEffect(() => {
    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      const uid = data?.session?.user?.id;
      if (!uid) return;
      const key = `beta_welcome_shown_${uid}`;
      if (localStorage.getItem(key)) return;
      setShow(true);
      localStorage.setItem(key, "1");
    });
    return () => { mounted = false; };
  }, []);

  if (!show) return null;

  return (
    <div className="betaOverlay" onClick={() => setShow(false)}>
      <div className="betaModal" onClick={(e) => e.stopPropagation()}>
        <div className="betaEmoji">&#128640;</div>
        <h2 className="betaTitle">Welcome to the Dawo Beta</h2>
        <p className="betaSubtitle">
          You&apos;re one of a small group testing Dawo before launch.
          Your feedback shapes the product.
        </p>
        <div className="betaFeatures">
          <div className="betaFeatureItem">
            <span className="betaFeatureIcon">&#128202;</span>
            <div>
              <strong>Full Pro access</strong>
              <span>Unlimited research, AI chat, and risk analytics during the beta</span>
            </div>
          </div>
          <div className="betaFeatureItem">
            <span className="betaFeatureIcon">&#128172;</span>
            <div>
              <strong>We want your feedback</strong>
              <span>Use the feedback button (bottom-right) to report bugs or request features</span>
            </div>
          </div>
          <div className="betaFeatureItem">
            <span className="betaFeatureIcon">&#128274;</span>
            <div>
              <strong>Your data is private</strong>
              <span>Portfolio data is not used for AI model training. Analysis stays between you and Dawo.</span>
            </div>
          </div>
        </div>
        <button className="betaDismissBtn" onClick={() => setShow(false)}>
          Get Started
        </button>
      </div>
    </div>
  );
}
