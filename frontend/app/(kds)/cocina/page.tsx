'use client'

/**
 * La pantalla Cocina ya no existe: las cocineras no usan el sistema. Lo que hay que pedirles está en Comandas.
 * Quien todavía tenga guardada esta dirección llega allá.
 */
import { useEffect } from 'react'
import { useRouter } from 'next/navigation'

export default function PantallaCocina() {
  const router = useRouter()
  useEffect(() => { router.replace('/comandas') }, [router])
  return null
}
