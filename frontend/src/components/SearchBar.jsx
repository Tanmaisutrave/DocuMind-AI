import { Search, X } from "lucide-react";

export default function SearchBar({
  value = "",
  onChange,
  onSubmit,
  placeholder = "Search documents...",
  className = "",
}) {
  const handleFormSubmit = (event) => {
    event.preventDefault();
    onSubmit?.(value);
  };

  return (
    <form
      onSubmit={handleFormSubmit}
      className={`relative flex items-center ${className}`}
      role="search"
    >
      <Search
        className="pointer-events-none absolute left-3.5 h-4 w-4 text-[var(--text-secondary)]"
        aria-hidden="true"
      />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange?.(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="w-full rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-2 pr-9 pl-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)] focus:border-[#164E3D]/50 focus:outline-none"
      />
      {value && onChange && (
        <button
          type="button"
          onClick={() => onChange("")}
          className="absolute right-3 rounded-full p-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-muted)] hover:text-[var(--text-primary)]"
          aria-label="Clear search"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </form>
  );
}
