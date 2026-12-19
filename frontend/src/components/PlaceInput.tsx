import { useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { isAbort, searchPlaces } from "../api";
import { useDebounced } from "../hooks/useDebounced";
import type { Place } from "../types";

interface Props {
  label: string;
  placeholder: string;
  icon?: ReactNode;
  value: Place | null;
  onChange: (place: Place | null) => void;
  error?: string;
}

type Status = "idle" | "loading" | "empty" | "error";

/** Address / city autocomplete backed by /api/geocode/. The parent only ever receives a resolved Place. */
export function PlaceInput({ label, placeholder, icon, value, onChange, error }: Props) {
  const id = useId();
  const listId = `${id}-list`;
  const [text, setText] = useState(value?.label ?? "");
  const [options, setOptions] = useState<Place[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [status, setStatus] = useState<Status>("idle");
  const userTyped = useRef(false);
  const debounced = useDebounced(text.trim(), 300);

  // The parent can set a place directly (e.g. "Try an example").
  useEffect(() => {
    if (value) {
      userTyped.current = false;
      setText(value.label);
    }
  }, [value]);

  useEffect(() => {
    if (!userTyped.current || debounced.length < 3) {
      setOptions([]);
      setStatus("idle");
      return;
    }
    const controller = new AbortController();
    setStatus("loading");
    searchPlaces(debounced, controller.signal)
      .then((results) => {
        setOptions(results);
        setActive(-1);
        setStatus(results.length ? "idle" : "empty");
      })
      .catch((e) => {
        if (!isAbort(e)) setStatus("error");
      });
    return () => controller.abort();
  }, [debounced]);

  const choose = (place: Place) => {
    userTyped.current = false;
    setText(place.label);
    setOpen(false);
    onChange(place);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, options.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && open && active >= 0 && options[active]) {
      e.preventDefault();
      choose(options[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const message =
    status === "loading" ? "Searching…" : status === "empty" ? "No matching places." : status === "error" ? "Search is unavailable right now." : "";
  const showList = open && (options.length > 0 || message !== "");

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="combo">
        {icon && <span className="lead-icon">{icon}</span>}
        <input
          id={id}
          className={icon ? "with-icon" : undefined}
          type="text"
          role="combobox"
          autoComplete="off"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={active >= 0 ? `${id}-opt-${active}` : undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          placeholder={placeholder}
          value={text}
          onChange={(e) => {
            userTyped.current = true;
            setText(e.target.value);
            setOpen(true);
            if (value) onChange(null); // editing invalidates the previous selection
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
        {value && <span className="check" aria-label="Location confirmed" title="Location confirmed">✓</span>}
        {showList && (
          <ul id={listId} role="listbox" className="options" onMouseDown={(e) => e.preventDefault()}>
            {options.map((place, i) => (
              <li
                key={`${place.lat},${place.lon},${i}`}
                id={`${id}-opt-${i}`}
                role="option"
                aria-selected={i === active}
                className={i === active ? "active" : undefined}
                onClick={() => choose(place)}
                onMouseEnter={() => setActive(i)}
              >
                {place.label}
              </li>
            ))}
            {message && <li className="status" role="presentation">{message}</li>}
          </ul>
        )}
      </div>
      {error && (
        <p id={`${id}-error`} className="field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
