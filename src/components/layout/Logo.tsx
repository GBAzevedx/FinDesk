/** Marca original do FinDesk: livro-razão estilizado (três linhas) com marca de conferência. */
export function LogoMark({ className = "size-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden focusable="false">
      <rect width="32" height="32" rx="8" fill="var(--primary)" />
      <rect x="8" y="9" width="11" height="2.6" rx="1.3" fill="var(--primary-fg)" />
      <rect x="8" y="14.7" width="7.5" height="2.6" rx="1.3" fill="var(--primary-fg)" opacity="0.85" />
      <rect x="8" y="20.4" width="5" height="2.6" rx="1.3" fill="var(--primary-fg)" opacity="0.7" />
      <path d="M17.2 19.6l2.6 2.6 4.9-6" fill="none" stroke="var(--primary-fg)" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
