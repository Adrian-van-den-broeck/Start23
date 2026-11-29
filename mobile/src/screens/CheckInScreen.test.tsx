import * as SecureStore from 'expo-secure-store';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import * as api from '../api/client';
import type { CheckInContextCandidateResponse, CheckInRestriction, WeeklyCheckIn } from '../api/types';
import fixtures from '../../../docs/ui/evidence/final-visual-batch-12/public-fixtures.json';
import { activePlan, pendingPlan, proposal, workout } from '../features/planning/planning.test-fixtures';
import { LanguageProvider } from '../i18n/LanguageProvider';
import { CheckInScreen } from './CheckInScreen';
jest.mock('expo-secure-store', () => ({ getItemAsync: jest.fn(async () => null), setItemAsync: jest.fn(async () => undefined), WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'unlocked' }));
jest.mock('../api/client', () => ({ approvePlanProposal: jest.fn(), confirmWeeklyCheckInContext: jest.fn(), createCheckInPlanProposal: jest.fn(), extractWeeklyCheckInContextCandidate: jest.fn(), getWeeklyPlan: jest.fn(), saveWeeklyCheckInContext: jest.fn(), startWeeklyCheckIn: jest.fn() }));
const open = fixtures.open as WeeklyCheckIn;
const saved = fixtures.saved as WeeklyCheckIn;
const confirmed = fixtures.confirmed as WeeklyCheckIn;
// Thursday before the fixture week, so the default week choice is the fixture's Monday 2026-10-12.
// Only Date is faked; timers stay real for the async UI.
beforeEach(() => { jest.useFakeTimers({ now: new Date('2026-10-08T10:00:00Z'), doNotFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'setImmediate', 'clearImmediate', 'queueMicrotask', 'nextTick', 'requestAnimationFrame', 'cancelAnimationFrame', 'performance', 'hrtime'] }); });
afterEach(() => { jest.useRealTimers(); });
beforeEach(() => { jest.clearAllMocks(); jest.mocked(SecureStore.getItemAsync).mockResolvedValue(null); jest.mocked(api.startWeeklyCheckIn).mockResolvedValue(open); jest.mocked(api.saveWeeklyCheckInContext).mockResolvedValue(saved); jest.mocked(api.confirmWeeklyCheckInContext).mockResolvedValue(confirmed); });
async function surface(state = open) {
  jest.mocked(api.startWeeklyCheckIn).mockResolvedValue(state);
  const back = jest.fn(); const signOut = jest.fn(async () => undefined);
  const view = await render(<LanguageProvider><CheckInScreen accessToken="athlete-token" onBack={back} onSignOut={signOut} /></LanguageProvider>);
  expect(view.getByRole('button', { name: 'Week start op maandag: Volgende week · 12 oktober' })).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Start check-in' }));
  await view.findByText(state.context?.state === 'confirmed' ? 'Klaar voor het voorstel' : 'Week van 12 oktober');
  return { view, back, signOut };
}
test('entry starts the exact week and keeps back/sign-out callbacks', async () => {
  const { view, back, signOut } = await surface();
  expect(api.startWeeklyCheckIn).toHaveBeenCalledWith('athlete-token', open.week_start);
  expect(view.getByRole('button', { name: 'Context opslaan' })).toBeDisabled();
  await fireEvent.press(view.getByRole('button', { name: 'Weekplanning' }));
  await fireEvent.press(view.getByRole('button', { name: 'Afmelden' }));
  expect(back).toHaveBeenCalledTimes(1); expect(signOut).toHaveBeenCalledTimes(1);
  expect(api.saveWeeklyCheckInContext).not.toHaveBeenCalled();
});
test('choices stay drafts; exact structured revision payload precedes separate confirmation', async () => {
  const { view } = await surface();
  await fireEvent.press(view.getByRole('checkbox', { name: 'Wo' }));
  await fireEvent.press(view.getByRole('radio', { name: 'Hoog' }));
  await fireEvent.press(view.getByRole('checkbox', { name: 'Vermoeidheid' }));
  // One tap per discipline: the choices are on the page, not behind a sheet.
  expect(view.getByRole('radio', { name: 'Lopen: Vrij' })).toBeChecked();
  await fireEvent.press(view.getByRole('radio', { name: 'Lopen: Professioneel advies' }));
  expect(view.getByRole('radio', { name: 'Lopen: Professioneel advies' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Lopen: Vrij' })).not.toBeChecked();
  expect(view.getByRole('radio', { name: 'Fietsen: Vrij' })).toBeChecked();
  await fireEvent.changeText(view.getByLabelText('Advies en herleidbare bron'), 'Fysiotherapeut: alleen rustig');
  await fireEvent.press(view.getByRole('checkbox', { name: 'Ik heb mijn terugkerende sportactiviteiten voor deze week gecontroleerd.' }));
  expect(api.saveWeeklyCheckInContext).not.toHaveBeenCalled();
  await fireEvent.press(view.getByRole('button', { name: 'Context opslaan' }));
  await waitFor(() => expect(api.saveWeeklyCheckInContext).toHaveBeenCalledTimes(1));
  expect(api.saveWeeklyCheckInContext).toHaveBeenCalledWith('athlete-token', open.id, expect.objectContaining({ expected_revision: 0, blocked_dates: ['2026-10-14'], fatigue_level: 'high', missed_workout_reasons: ['fatigue'], recurring_activities_confirmed: true, restrictions: expect.arrayContaining([expect.objectContaining({ discipline: 'run', status: 'professional_restricted', source: 'physiotherapist', athlete_plan_choice: 'keep_blocked', professional_advice: 'Fysiotherapeut: alleen rustig', professional_advice_at: expect.any(String) })]) }));
  await view.findByRole('button', { name: 'Deze context bevestigen' });
  expect(api.confirmWeeklyCheckInContext).not.toHaveBeenCalled(); expect(api.createCheckInPlanProposal).not.toHaveBeenCalled();
  await fireEvent.press(view.getByRole('button', { name: 'Deze context bevestigen' }));
  await view.findByText('Context bevestigd');
  expect(api.confirmWeeklyCheckInContext).toHaveBeenCalledWith('athlete-token', open.id, saved.context!.revision, saved.context!.fingerprint);
  expect(api.createCheckInPlanProposal).not.toHaveBeenCalled(); expect(api.approvePlanProposal).not.toHaveBeenCalled();
});
test('saved answers hydrate selection and provenance while confirmation remains explicit', async () => {
  const { view } = await surface(saved);
  expect(view.getByRole('checkbox', { name: 'Wo' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Matig' })).toBeChecked();
  expect(view.getByRole('checkbox', { name: 'Tijd' })).toBeChecked();
  expect(view.getByText(/Bron: gestructureerd formulier/)).toBeTruthy();
  expect(view.getByText('Clubtraining')).toBeTruthy();
  expect(view.queryByText('Context bevestigd')).toBeNull();
});
test('temporary extraction only copies candidate drafts and never chooses an injury restriction', async () => {
  jest.mocked(api.extractWeeklyCheckInContextCandidate).mockResolvedValue({ ...fixtures.candidate, source: 'llm' } as CheckInContextCandidateResponse);
  const { view } = await surface();
  await fireEvent.changeText(view.getByLabelText('Vertel kort wat er deze week speelt (optioneel)'), ' Woensdag niet beschikbaar ');
  await fireEvent.press(view.getByRole('button', { name: 'Maak invulvoorstel' }));
  await view.findByText('Controleer het invulvoorstel');
  expect(api.extractWeeklyCheckInContextCandidate).toHaveBeenCalledWith('athlete-token', open.id, 'Woensdag niet beschikbaar');
  await fireEvent.press(view.getByRole('button', { name: 'Neem datums, vermoeidheid en redenen over' }));
  expect(view.getByRole('checkbox', { name: 'Wo' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Hoog' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Lopen: Vrij' })).toBeChecked();
  for (const choice of ['Alleen rustig', 'Geblokkeerd', 'Professioneel advies']) expect(view.getByRole('radio', { name: 'Lopen: ' + choice })).not.toBeChecked();
  expect(api.saveWeeklyCheckInContext).not.toHaveBeenCalled(); expect(api.confirmWeeklyCheckInContext).not.toHaveBeenCalled();
});
test('autofill fallback leaves manually entered answers available to save', async () => {
  jest.mocked(api.extractWeeklyCheckInContextCandidate).mockResolvedValue({
    source: 'deterministic_fallback',
    requires_structured_confirmation: true,
    candidate: { blocked_dates: [], fatigue_level: null, missed_workout_reasons: [], possible_injury_disciplines: [], agenda_context: [], clarifying_questions: [] },
  });
  const { view } = await surface(saved);
  await fireEvent.changeText(view.getByLabelText('Vertel kort wat er deze week speelt (optioneel)'), 'Zaterdag kan ik niet trainen. Ik ben licht vermoeid.');
  await fireEvent.press(view.getByRole('button', { name: 'Maak invulvoorstel' }));
  await view.findByText(/Automatisch invullen is nu niet beschikbaar/);
  expect(view.queryByRole('button', { name: 'Neem datums, vermoeidheid en redenen over' })).toBeNull();
  expect(view.getByRole('checkbox', { name: 'Wo' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Matig' })).toBeChecked();
  expect(view.getByRole('checkbox', { name: 'Tijd' })).toBeChecked();
  expect(api.saveWeeklyCheckInContext).not.toHaveBeenCalled();
});
test('external sport retains time/duration/flags and explicit add/remove', async () => {
  const { view } = await surface();
  await fireEvent.press(view.getByRole('button', { name: 'Toevoegen' }));
  await view.findByRole('alert', { name: 'Vul voor de extra activiteit een naam en geldige duur in.' });
  await fireEvent.changeText(view.getByLabelText('Naam extra activiteit'), 'Clubtraining');
  // Time and duration are touch pickers limited to the check-in week.
  await fireEvent.press(view.getByRole('button', { name: 'Tijdstip: ma 12 okt · 18:00' }));
  await fireEvent.press(view.getByRole('radio', { name: 'do 15 okt' }));
  await fireEvent.press(view.getByRole('button', { name: 'Klaar' }));
  expect(view.getByRole('button', { name: 'Tijdstip: do 15 okt · 18:00' })).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Geplande duur: 01:00:00' }));
  await fireEvent.press(view.getByRole('radio', { name: '15 min' }));
  await fireEvent.press(view.getByRole('button', { name: 'Klaar' }));
  await fireEvent.press(view.getByRole('checkbox', { name: 'Terugkerend' }));
  await fireEvent.press(view.getByRole('button', { name: 'Toevoegen' }));
  await view.findByText('Clubtraining');
  expect(view.getByText('Lopen · 75 min · inspannend · terugkerend')).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Verwijderen' }));
  expect(view.queryByText('Clubtraining')).toBeNull(); expect(api.saveWeeklyCheckInContext).not.toHaveBeenCalled();
});
test('real documented proposal failure retains confirmed context and never shows completion/approval', async () => {
  const message = 'De wijziging kon niet veilig worden opgeslagen. Probeer opnieuw.';
  jest.mocked(api.createCheckInPlanProposal).mockRejectedValue(new Error(message));
  const { view } = await surface(confirmed);
  await fireEvent.press(view.getByRole('button', { name: 'Maak planvoorstel' }));
  await view.findByRole('alert', { name: message });
  expect(view.getByText('Context bevestigd')).toBeTruthy();
  expect(view.getByRole('button', { name: 'Maak planvoorstel' })).toBeEnabled();
  expect(view.queryByRole('button', { name: 'Voorstel goedkeuren' })).toBeNull();
  expect(api.createCheckInPlanProposal).toHaveBeenCalledWith('athlete-token', open.id);
  expect(api.approvePlanProposal).not.toHaveBeenCalled();
});
test('next-week review shows the proposed session durations and weekly total before approval', async () => {
  jest.mocked(api.createCheckInPlanProposal).mockResolvedValue({ proposal, plan: {
    ...pendingPlan, total_duration_minutes: '240', workouts: [
      { ...workout, name: 'Eerste duurloop', duration_minutes: '90' },
      { ...workout, id: 'second', name: 'Tweede duurloop', duration_minutes: '150' },
    ],
  } });
  const { view } = await surface(confirmed);
  await fireEvent.press(view.getByRole('button', { name: 'Maak planvoorstel' }));
  await view.findByText('Totale trainingsduur 240 min');
  expect(view.getByText(/Eerste duurloop/)).toBeTruthy();
  expect(view.getByText('90 min')).toBeTruthy();
  expect(view.getByText('150 min')).toBeTruthy();
  expect(api.approvePlanProposal).not.toHaveBeenCalled();
});
test('English preference translates the check-in form, choices and extra activity copy', async () => {
  jest.mocked(SecureStore.getItemAsync).mockResolvedValue('en');
  const view = await render(<LanguageProvider><CheckInScreen accessToken="athlete-token" onBack={jest.fn()} onSignOut={jest.fn(async () => undefined)} /></LanguageProvider>);
  await view.findByText('Prepare your next week');
  expect(view.getByText('Without AI')).toBeTruthy();
  expect(view.getByRole('button', { name: 'Week starts on Monday: Next week · 12 October' })).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Start check-in' }));
  await view.findByText('Week of 12 October');
  expect(view.getByText('Which days are fully blocked?')).toBeTruthy();
  expect(view.getByRole('checkbox', { name: 'Wed' })).toBeTruthy();
  expect(view.getByRole('radio', { name: 'Moderate' })).toBeTruthy();
  expect(view.getByRole('checkbox', { name: 'Weather' })).toBeTruthy();
  expect(view.getByRole('radio', { name: 'Running: Unrestricted' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Running: Professional advice' })).toBeTruthy();
  expect(view.getByRole('button', { name: 'Suggest answers' })).toBeTruthy();
  expect(view.getByRole('button', { name: 'Save context' })).toBeDisabled();
  expect(view.getByRole('button', { name: 'Weekly plan' })).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Add' }));
  await view.findByRole('alert', { name: 'Enter a name and a valid duration for the extra activity.' });
  await fireEvent.changeText(view.getByLabelText('Extra activity name'), 'Club session');
  await fireEvent.press(view.getByRole('checkbox', { name: 'Recurring' }));
  await fireEvent.press(view.getByRole('button', { name: 'Add' }));
  expect(await view.findByText('Running · 60 min · strenuous · recurring')).toBeTruthy();
  expect(view.queryByText('Bereid je volgende week voor')).toBeNull();
});
const blockedRun = { discipline: 'run', status: 'self_reported_blocked', source: 'athlete', athlete_plan_choice: 'keep_blocked' } as const;
const physicianSwim = { discipline: 'swim', status: 'professional_restricted', source: 'physician', athlete_plan_choice: 'keep_blocked', professional_advice: 'Huisarts: niet zwemmen', professional_advice_at: '2026-10-05T09:00:00Z' } as const;
const withRestrictions = (restrictions: CheckInRestriction[], revision = 3): WeeklyCheckIn => ({
  ...saved, context_revision: revision, context: { ...saved.context!, revision, fingerprint: `fingerprint-${revision}`, restrictions },
});
test('resuming a saved check-in keeps its restrictions when another answer changes', async () => {
  const resumed = withRestrictions([blockedRun, physicianSwim]);
  const { view } = await surface(resumed);
  expect(view.getByRole('radio', { name: 'Lopen: Geblokkeerd' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Zwemmen: Professioneel advies' })).toBeChecked();
  expect(view.getByRole('radio', { name: 'Fietsen: Vrij' })).toBeChecked();
  expect(view.getByRole('checkbox', { name: 'Ik begrijp dat alarmsymptomen medische beoordeling vragen en niet door dit plan worden beoordeeld.' })).toBeChecked();
  expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeEnabled();
  await fireEvent.press(view.getByRole('radio', { name: 'Hoog' }));
  expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeDisabled();
  expect(view.getByText('Je hebt antwoorden aangepast. Sla ze eerst op, daarna kun je bevestigen.')).toBeTruthy();
  await fireEvent.press(view.getByRole('button', { name: 'Context opslaan' }));
  await waitFor(() => expect(api.saveWeeklyCheckInContext).toHaveBeenCalledTimes(1));
  const payload = jest.mocked(api.saveWeeklyCheckInContext).mock.calls[0]![2];
  expect(payload).toEqual(expect.objectContaining({ expected_revision: 3, fatigue_level: 'high', alarm_symptoms_acknowledged: true }));
  // The saved decisions go back unchanged, including the physician source and the original advice date.
  expect(payload.restrictions).toEqual(expect.arrayContaining([blockedRun, physicianSwim]));
  expect(payload.restrictions).toHaveLength(3);
});
test('a restriction added after saving must be saved before it can be confirmed', async () => {
  const { view } = await surface(saved);
  expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeEnabled();
  await fireEvent.press(view.getByRole('radio', { name: 'Lopen: Geblokkeerd' }));
  expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeDisabled();
  await fireEvent.press(view.getByRole('button', { name: 'Deze context bevestigen' }));
  expect(api.confirmWeeklyCheckInContext).not.toHaveBeenCalled();
  // Switching back to the saved answer makes the screen match what was saved again.
  await fireEvent.press(view.getByRole('radio', { name: 'Lopen: Vrij' }));
  expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeEnabled();
  await fireEvent.press(view.getByRole('radio', { name: 'Lopen: Geblokkeerd' }));
  jest.mocked(api.saveWeeklyCheckInContext).mockResolvedValue(withRestrictions([blockedRun], 4));
  await fireEvent.press(view.getByRole('button', { name: 'Context opslaan' }));
  await waitFor(() => expect(view.getByRole('button', { name: 'Deze context bevestigen' })).toBeEnabled());
  expect(jest.mocked(api.saveWeeklyCheckInContext).mock.calls[0]![2].restrictions).toEqual(expect.arrayContaining([blockedRun]));
  expect(view.getByRole('radio', { name: 'Lopen: Geblokkeerd' })).toBeChecked();
  await fireEvent.press(view.getByRole('button', { name: 'Deze context bevestigen' }));
  await waitFor(() => expect(api.confirmWeeklyCheckInContext).toHaveBeenCalledWith('athlete-token', open.id, 4, 'fingerprint-4'));
});
async function reopenCompleted(state: 'pending' | 'applied' | 'expired') {
  const completed = { ...confirmed, status: 'completed', plan_proposal_id: proposal.id } as WeeklyCheckIn;
  jest.mocked(api.startWeeklyCheckIn).mockResolvedValue(completed);
  jest.mocked(api.createCheckInPlanProposal).mockResolvedValue({ proposal: { ...proposal, state }, plan: { ...pendingPlan, proposal: { ...proposal, state } } });
  const back = jest.fn();
  const view = await render(<LanguageProvider><CheckInScreen accessToken="athlete-token" onBack={back} onSignOut={jest.fn(async () => undefined)} /></LanguageProvider>);
  await fireEvent.press(view.getByRole('button', { name: 'Start check-in' }));
  await waitFor(() => expect(api.createCheckInPlanProposal).toHaveBeenCalledWith('athlete-token', completed.id));
  return { view, back };
}
test('reopening a completed check-in brings back its pending proposal for review', async () => {
  const { view } = await reopenCompleted('pending');
  expect(await view.findByRole('button', { name: 'Voorstel goedkeuren' })).toBeEnabled();
  expect(view.getByText('Wacht op jouw goedkeuring')).toBeTruthy();
  expect(api.approvePlanProposal).not.toHaveBeenCalled();
});
test('an already approved proposal offers the week instead of approving again', async () => {
  jest.mocked(api.getWeeklyPlan).mockResolvedValue(activePlan);
  const { view, back } = await reopenCompleted('applied');
  expect(await view.findByText('Je hebt dit voorstel goedgekeurd. Het staat nu in je week.')).toBeTruthy();
  expect(view.queryByRole('button', { name: 'Voorstel goedkeuren' })).toBeNull();
  await fireEvent.press(view.getByRole('button', { name: 'Naar je week' }));
  await waitFor(() => expect(back).toHaveBeenCalledTimes(1));
  expect(api.getWeeklyPlan).toHaveBeenCalledWith('athlete-token', pendingPlan.id);
  // Outside the training flow the approved plan is still the one restored on the next start.
  expect(SecureStore.setItemAsync).toHaveBeenCalledWith('start23.latest-plan-id', activePlan.id, expect.anything());
  expect(api.approvePlanProposal).not.toHaveBeenCalled();
});
test('a proposal that is no longer open cannot be approved from the check-in', async () => {
  const { view } = await reopenCompleted('expired');
  expect(await view.findByText('Dit voorstel staat niet meer open. Maak vanuit je week een nieuw plan.')).toBeTruthy();
  expect(view.queryByRole('button', { name: 'Voorstel goedkeuren' })).toBeNull();
});
test('a lost proposal response can be retried and shows the same proposal', async () => {
  jest.mocked(api.createCheckInPlanProposal)
    .mockRejectedValueOnce(new Error('Geen verbinding'))
    .mockResolvedValueOnce({ proposal, plan: pendingPlan });
  const { view } = await surface(confirmed);
  await fireEvent.press(view.getByRole('button', { name: 'Maak planvoorstel' }));
  await view.findByRole('alert', { name: 'Geen verbinding' });
  await fireEvent.press(view.getByRole('button', { name: 'Maak planvoorstel' }));
  expect(await view.findByRole('button', { name: 'Voorstel goedkeuren' })).toBeEnabled();
  expect(api.createCheckInPlanProposal).toHaveBeenNthCalledWith(2, 'athlete-token', open.id);
});
test('explains why saving the context waits for the recurring-activities check', async () => {
  const { view } = await surface();
  const hint = 'Vink eerst hierboven aan dat je je terugkerende sportactiviteiten hebt gecontroleerd.';
  expect(view.getByRole('button', { name: 'Context opslaan' })).toBeDisabled();
  expect(view.getByText(hint)).toBeTruthy();
  await fireEvent.press(view.getByRole('checkbox', { name: 'Ik heb mijn terugkerende sportactiviteiten voor deze week gecontroleerd.' }));
  expect(view.getByRole('button', { name: 'Context opslaan' })).toBeEnabled();
  expect(view.queryByText(hint)).toBeNull();
});
