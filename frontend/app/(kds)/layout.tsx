import { Marco } from '../../components/Marco'
import { Protegido } from '../../lib/sesion'

export default function LayoutKds({ children }: { children: React.ReactNode }) {
  return (
    <Protegido>
      <Marco>{children}</Marco>
    </Protegido>
  )
}
