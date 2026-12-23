import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AuthProvider, useAuth } from './AuthProvider';
import { onAuthStateChanged } from 'firebase/auth';

vi.mock('@/lib/firebase', () => ({
  auth: { currentUser: null },
  isDemoMode: true,
}));

vi.mock('firebase/auth', () => ({
  onAuthStateChanged: vi.fn(),
}));

const Probe = () => {
  const { user, loading } = useAuth();
  return <div data-testid="state">{loading ? 'loading' : (user as any)?.email}</div>;
};

describe('AuthProvider in demo mode', () => {
  it('signs in a local demo user without touching Firebase', () => {
    render(<AuthProvider><Probe /></AuthProvider>);
    expect(screen.getByTestId('state').textContent).toBe('demo@folio.local');
    expect(onAuthStateChanged).not.toHaveBeenCalled();
  });
});
