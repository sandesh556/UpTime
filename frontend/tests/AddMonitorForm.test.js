import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMonitor } from '../src/api'
import AddMonitorForm from '../src/components/AddMonitorForm.vue'

vi.mock('../src/api', () => ({
  createMonitor: vi.fn(),
}))

async function submitForm(url, name = '') {
  const wrapper = mount(AddMonitorForm)
  await wrapper.find('.url-input').setValue(url)
  if (name) await wrapper.find('.name-input').setValue(name)
  await wrapper.find('form').trigger('submit')
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('AddMonitorForm', () => {
  it('auto-prefixes https:// when no scheme is given', async () => {
    createMonitor.mockResolvedValue({ id: 1 })

    await submitForm('example.com')

    expect(createMonitor).toHaveBeenCalledWith({
      url: 'https://example.com',
      name: '',
    })
  })

  it('leaves a scheme-bearing URL untouched', async () => {
    createMonitor.mockResolvedValue({ id: 1 })

    await submitForm('http://internal.local:8080/health')

    expect(createMonitor).toHaveBeenCalledWith({
      url: 'http://internal.local:8080/health',
      name: '',
    })
  })

  it('shows the API error message inline when creation fails', async () => {
    createMonitor.mockRejectedValue(
      new Error('Monitor with this URL already exists')
    )

    const wrapper = await submitForm('example.com')

    const error = wrapper.find('.form-error')
    expect(error.exists()).toBe(true)
    expect(error.text()).toBe('Monitor with this URL already exists')
    expect(wrapper.emitted('added')).toBeUndefined()
  })

  it('clears the form and emits "added" on success', async () => {
    createMonitor.mockResolvedValue({ id: 1 })

    const wrapper = await submitForm('example.com', 'My site')

    expect(createMonitor).toHaveBeenCalledWith({
      url: 'https://example.com',
      name: 'My site',
    })
    expect(wrapper.find('.url-input').element.value).toBe('')
    expect(wrapper.find('.name-input').element.value).toBe('')
    expect(wrapper.find('.form-error').exists()).toBe(false)
    expect(wrapper.emitted('added')).toHaveLength(1)
  })
})
