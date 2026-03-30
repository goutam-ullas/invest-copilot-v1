"use client";

type Props = {
  message: string;
  variant?: "screen" | "card";
  showProgress?: boolean;
};

export function LoadingState({ message, variant = "screen", showProgress = false }: Props) {
  return (
    <div className={`dawoLoading dawoLoading--${variant}`}>
      <div style={{ textAlign: "center" }}>
        <div className="dawoLoadingMsg">{message}</div>
        {showProgress && (
          <div className="dawoLoadingBarTrack">
            <div className="dawoLoadingBar" />
          </div>
        )}
      </div>
    </div>
  );
}
