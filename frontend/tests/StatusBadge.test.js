import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import StatusBadge from '../src/components/StatusBadge.vue'

describe('StatusBadge', () => {
  it('renders an UP badge with a pulsing dot', () => {
    const wrapper = mount(StatusBadge, { props: { status: 'up' } })

    expect(wrapper.text()).toContain('UP')
    expect(wrapper.classes()).toContain('badge')
    expect(wrapper.classes()).toContain('up')
    expect(wrapper.find('.dot').exists()).toBe(true)
  })

  it('renders a DOWN badge with a pulsing dot and error tooltip', () => {
    const wrapper = mount(StatusBadge, {
      props: { status: 'down', error: 'Connection timed out' },
    })

    expect(wrapper.text()).toContain('DOWN')
    expect(wrapper.classes()).toContain('down')
    expect(wrapper.find('.dot').exists()).toBe(true)
    expect(wrapper.attributes('title')).toBe('Connection timed out')
  })

  it('renders a PENDING badge without a dot', () => {
    const wrapper = mount(StatusBadge, { props: { status: 'pending' } })

    expect(wrapper.text()).toContain('PENDING')
    expect(wrapper.classes()).toContain('pending')
    expect(wrapper.find('.dot').exists()).toBe(false)
  })
})
