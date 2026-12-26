/** The login page tells a rate-limited user how long to wait, instead of "incorrect password". */
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '../test-utils';
import { LoginPage } from '../pages/LoginPage';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('LoginPage', () => {
  it.each([
    [429, { 'Retry-After': '42' }, /Too many failed attempts. Try again in 42 seconds/],
    [401, {}, /incorrect password/i],
  ])('explains HTTP %i', async (status, headers, message) => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status, headers: headers as Record<string, string> })));
    render(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'guess' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText(message)).toBeInTheDocument();
  });
});
