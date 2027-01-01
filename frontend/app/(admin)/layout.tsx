import { Marco } from '../../components/Marco'
import { Protegido } from '../../lib/sesion'

export default function LayoutAdmin({ children }: { children: React.ReactNode }) {
  return (
    <Protegido>
      <Marco>{children}</Marco>
    </Protegido>
  )
}
