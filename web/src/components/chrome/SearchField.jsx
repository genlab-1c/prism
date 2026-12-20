import React from 'react';
import { Icon } from './Chrome.jsx';
import '../../styles/search-field.css';

export const SearchField = React.forwardRef(function SearchField({ label, children, ...props }, ref) {
  return (
    <label className="search-field">
      <Icon name="search" size={16} aria-hidden="true" />
      <input ref={ref} type="search" aria-label={label} {...props} />
      {children}
    </label>
  );
});
