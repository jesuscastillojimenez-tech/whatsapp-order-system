import { redirect } from 'next/navigation';

// El antiguo "Panel" se repartió en Hoy, Menú del día y WhatsApp
export default function PanelAnterior() {
  redirect('/dashboard');
}
