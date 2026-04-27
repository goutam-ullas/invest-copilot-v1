type Props = { src?: string; alt: string; caption?: string };

export function ProductScreenshot({ src, alt, caption }: Props) {
  return (
    <figure className="landingScreenshot">
      <div className="landingScreenshotFrame">
        {src ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={src} alt={alt} className="landingScreenshotImg" />
        ) : (
          <div className="landingScreenshotPlaceholder">
            <span className="landingScreenshotPlaceholderLabel">Screenshot</span>
            <span className="landingScreenshotPlaceholderAlt">{alt}</span>
          </div>
        )}
      </div>
      {caption && <figcaption className="landingScreenshotCaption">{caption}</figcaption>}
    </figure>
  );
}
